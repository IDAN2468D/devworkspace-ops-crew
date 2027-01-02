"""Client backends for MCP Tool #90 oref_alerts_ops (Phase 44 + Phase 45)."""

from __future__ import annotations

import json
from typing import Any, Protocol

import httpx

from shared.schemas_phase44_oref import (
    OREF_INVALID_INPUT,
    OREF_UPSTREAM_UNAVAILABLE,
    SAFETY_DISCLAIMER,
    OrefAlert,
    OrefAlertError,
    wrap_untrusted_oref,
)
from shared.schemas_phase45_oref import (
    OrefStatsResponse,
    classify_threat_category,
    mask_chat_id,
)


class OrefAlertsBackend(Protocol):
    def get_active(self, city: str | None = None) -> dict[str, Any]: ...
    def get_history(self, city: str | None = None, limit: int = 20) -> dict[str, Any]: ...
    def get_status(self) -> dict[str, Any]: ...
    def list_subscriptions(self) -> list[str]: ...


def sanitize_alert(raw: dict[str, Any] | OrefAlert) -> OrefAlert:
    """Wrap raw alert text inside <untrusted_data source="oref_alerts">."""
    a = raw if isinstance(raw, OrefAlert) else OrefAlert.model_validate(raw)
    body = json.dumps({"id": a.id, "title": a.title, "desc": a.desc, "cities": a.cities}, ensure_ascii=False)
    return a.model_copy(update={"untrusted_data": wrap_untrusted_oref(body)})


def filter_city(alerts: list[OrefAlert], city: str | None) -> list[OrefAlert]:
    """Filter alerts by substring match on city names; '*' returns all."""
    if not city or city.strip() == "*":
        return alerts
    needle = city.strip()
    return [a for a in alerts if any(needle in c or c in needle for c in a.cities)]


def mask_profile_chat_id(profile: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of a subscription profile with chat_id masked."""
    masked = mask_chat_id(profile.get("chat_id") or profile.get("chat_id_masked"))
    out = {k: v for k, v in profile.items() if k != "chat_id"}
    out["chat_id_masked"] = masked
    return out


class InMemoryOrefAlertsClient:
    """Deterministic offline fallback client mirroring oref-alerts-service responses."""

    def __init__(
        self, *, active_alerts: list[OrefAlert] | None = None,
        history_alerts: list[OrefAlert] | None = None,
        subscriptions: list[str] | None = None,
        profiles: list[dict[str, Any]] | None = None,
    ) -> None:
        self._active = [sanitize_alert(a) for a in (active_alerts or [])]
        default_hist = [OrefAlert(
            id="mock-hist-001", cat="1", title="ירי רקטות וטילים (בדיקה מקומית)",
            desc="היכנסו למרחב המוגן ושהו בו 10 דקות (Offline Mock).",
            cities=["ראשון לציון - מרכז", "תל אביב - דרום העיר ויפו"],
            alert_date="2027-01-01T12:00:00Z", source="offline_fallback",
        )]
        self._history = [sanitize_alert(a) for a in (history_alerts if history_alerts is not None else default_hist)]
        self._subscriptions = list(subscriptions or ["*"])
        self._profiles = [dict(p) for p in (profiles or [])]

    def get_active(self, city: str | None = None) -> dict[str, Any]:
        items = filter_city(list(self._active), city)
        return {"mode": "offline_fallback", "poller_state": "offline_fallback", "active": bool(items), "alerts": [a.model_dump(mode="json") for a in items], "safety_disclaimer": SAFETY_DISCLAIMER}

    def get_history(self, city: str | None = None, limit: int = 20) -> dict[str, Any]:
        items = filter_city(list(self._history), city)[: max(1, min(int(limit), 100))]
        return {"mode": "offline_fallback", "alerts": [a.model_dump(mode="json") for a in items], "safety_disclaimer": SAFETY_DISCLAIMER}

    def get_status(self) -> dict[str, Any]:
        return {
            "service": "oref-alerts-service", "status": "ok", "poller_state": "offline_fallback",
            "mode": "offline_fallback", "live_enabled": False, "active_count": len(self._active),
            "history_count": len(self._history), "dedup_cache_size": 0,
            "target_cities": list(self._subscriptions), "safety_disclaimer": SAFETY_DISCLAIMER,
        }

    def list_subscriptions(self) -> list[str]:
        return list(self._subscriptions)

    def get_stats(self, days: int = 7, include_drills: bool = False) -> dict[str, Any]:
        by_cat: dict[str, int] = {}
        city_counts: dict[str, int] = {}
        for alert in self._history:
            cat = str(classify_threat_category(alert.cat)["threat_category"])
            by_cat[cat] = by_cat.get(cat, 0) + 1
            for city in alert.cities:
                city_counts[city] = city_counts.get(city, 0) + 1
        top_cities = [{"city": k, "count": v} for k, v in sorted(city_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:10]]
        stats = OrefStatsResponse(
            ok=True, window_days=max(1, min(int(days), 90)), total_alerts=len(self._history),
            previous_window_alerts=0, weekly_delta_pct=0.0, peak_hours=[], top_cities=top_cities,
            by_category=by_cat, chart_png_base64=None, read_only=True, query_limit_applied=500,
            safety_disclaimer=SAFETY_DISCLAIMER,
        )
        return {**stats.model_dump(mode="json"), "mode": "offline_fallback", "include_drills": include_drills}

    def list_profiles(self, tenant_id: str | None = None, chat_id: str | None = None) -> dict[str, Any]:
        items = [p for p in self._profiles if (not tenant_id or str(p.get("tenant_id") or "") == tenant_id) and (not chat_id or str(p.get("chat_id") or "") == str(chat_id))]
        return {"ok": True, "mode": "offline_fallback", "profiles": [mask_profile_chat_id(p) for p in items], "safety_disclaimer": SAFETY_DISCLAIMER}


class HttpOrefAlertsClient:
    """Sync HTTP client talking to oref-alerts-service (:8017)."""

    def __init__(self, base_url: str, timeout_seconds: float = 5.0, transport: httpx.BaseTransport | None = None) -> None:
        cleaned = (base_url or "").strip().rstrip("/")
        if not cleaned.startswith(("http://", "https://")):
            raise OrefAlertError(f"{OREF_INVALID_INPUT}: invalid URL '{cleaned}'.", code=OREF_INVALID_INPUT, status_code=400)
        self.base_url, self.timeout_seconds, self._transport = cleaned, max(1.0, min(float(timeout_seconds), 15.0)), transport

    def _get_json(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        try:
            with httpx.Client(timeout=self.timeout_seconds, transport=self._transport) as http:
                resp = http.get(f"{self.base_url}{path}", params=params)
                resp.raise_for_status()
                data = resp.json()
                if not isinstance(data, dict):
                    raise ValueError("Expected JSON object from oref-alerts-service")
                return data
        except (httpx.HTTPError, ValueError) as exc:
            raise OrefAlertError(f"{OREF_UPSTREAM_UNAVAILABLE}: failed calling {path}: {exc}", code=OREF_UPSTREAM_UNAVAILABLE, status_code=503) from exc

    def get_active(self, city: str | None = None) -> dict[str, Any]:
        return self._get_json("/api/v1/oref/active", {"city": city} if city else None)

    def get_history(self, city: str | None = None, limit: int = 20) -> dict[str, Any]:
        params: dict[str, Any] = {"limit": max(1, min(int(limit), 100))}
        if city:
            params["city"] = city
        return self._get_json("/api/v1/oref/history", params)

    def get_status(self) -> dict[str, Any]:
        return self._get_json("/api/v1/oref/status")

    def list_subscriptions(self) -> list[str]:
        subs = self._get_json("/api/v1/oref/subscriptions").get("subscriptions")
        return [str(s) for s in subs] if isinstance(subs, list) else ["*"]

    def get_stats(self, days: int = 7, include_drills: bool = False) -> dict[str, Any]:
        return self._get_json("/api/v1/oref/stats", {"days": max(1, min(int(days), 90)), "include_drills": include_drills})

    def list_profiles(self, tenant_id: str | None = None, chat_id: str | None = None) -> dict[str, Any]:
        params = {k: str(v) for k, v in (("tenant_id", tenant_id), ("chat_id", chat_id)) if v}
        data = self._get_json("/api/v1/oref/profiles", params or None)
        if isinstance(data.get("profiles"), list):
            data["profiles"] = [mask_profile_chat_id(p) for p in data["profiles"] if isinstance(p, dict)]
        return data
