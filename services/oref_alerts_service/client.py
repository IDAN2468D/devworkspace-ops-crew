"""Async HTTP client for Pikud HaOref JSON feeds with SSRF allowlist, BOM handling, and v2 enrichment."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import httpx

from shared.oref_migun_data import format_migun_label_he, resolve_strictest_migun
from shared.schemas_phase44_oref import (
    OREF_ALERTS_URL,
    OREF_HISTORY_URL,
    OREF_UPSTREAM_UNAVAILABLE,
    OrefAlertError,
    parse_oref_json_bytes,
    validate_oref_url,
    wrap_untrusted_oref,
)
from shared.schemas_phase45_oref import OrefAlertV2, classify_threat_category

OREF_HEADERS: dict[str, str] = {
    "Accept": "application/json, text/javascript, */*; q=0.01",
    "Accept-Language": "he,en-US;q=0.9,en;q=0.8",
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "X-Requested-With": "XMLHttpRequest",
    "Referer": "https://www.oref.org.il/12481-he/PikudHaOref.aspx",
}


def build_alert_from_payload(
    payload: dict[str, Any], *, source: str = "live", is_drill: bool = False,
) -> OrefAlertV2:
    """Convert raw Pikud HaOref dict into sanitized, enriched OrefAlertV2 (Phase 44 compatible)."""
    raw_id = str(payload.get("id") or "").strip() or f"oref-{int(datetime.now(UTC).timestamp())}"
    cities_raw = payload.get("data") or []
    if isinstance(cities_raw, str):
        cities = [c.strip() for c in cities_raw.split(",") if c.strip()]
    else:
        cities = [str(c).strip() for c in cities_raw if str(c).strip()]
    title = str(payload.get("title") or "").strip()
    desc = str(payload.get("desc") or "").strip()
    cat_raw = "1" if "cat" not in payload else str(payload.get("cat") if payload.get("cat") is not None else "").strip()
    meta = classify_threat_category(cat_raw, title=title)
    migun_min, migun_map = resolve_strictest_migun(cities)
    alert_date = str(payload.get("alertDate") or datetime.now(UTC).isoformat()).strip()
    wrapped = wrap_untrusted_oref(
        json.dumps({"id": raw_id, "title": title, "desc": desc, "cities": cities}, ensure_ascii=False)
    )
    return OrefAlertV2(
        id=raw_id,
        cat=cat_raw,
        title=title,
        desc=desc,
        cities=cities,
        alert_date=alert_date,
        untrusted_data=wrapped,
        source=source,
        threat_category=meta["threat_category"],
        threat_label_he=meta["threat_label_he"],
        threat_label_en=meta["threat_label_en"],
        severity=meta["severity"],
        map_color_hex=meta["map_color_hex"],
        is_pre_alert=meta["is_pre_alert"],
        is_all_clear=meta["is_all_clear"],
        is_drill=is_drill or source == "drill",
        migun_seconds=migun_min,
        migun_by_city=migun_map,
        migun_label_he=format_migun_label_he(migun_min),
    )


def _mock_history_alerts() -> list[OrefAlertV2]:
    sample = {
        "id": "mock-hist-001",
        "cat": "1",
        "title": "ירי רקטות וטילים (בדיקה מקומית)",
        "desc": "היכנסו למרחב המוגן ושהו בו 10 דקות (Offline Mock).",
        "data": ["ראשון לציון - מרכז", "תל אביב - דרום העיר ויפו"],
        "alertDate": "2027-01-01T12:00:00Z",
    }
    return [build_alert_from_payload(sample, source="offline_fallback")]


class OrefClient:
    """Thin SSRF-guarded async client for official Pikud HaOref JSON feeds."""

    def __init__(
        self,
        *,
        alerts_url: str = OREF_ALERTS_URL,
        history_url: str = OREF_HISTORY_URL,
        live_enabled: bool = False,
        offline_fallback: bool = True,
        timeout_seconds: float = 5.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.alerts_url = validate_oref_url(alerts_url)
        self.history_url = validate_oref_url(history_url)
        self.live_enabled = live_enabled
        self.offline_fallback = offline_fallback
        self.timeout_seconds = max(1.0, min(float(timeout_seconds), 10.0))
        self._transport = transport

    async def _fetch_json(self, url: str) -> dict[str, Any] | list[dict[str, Any]] | None:
        safe_url = validate_oref_url(url)
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds, transport=self._transport) as client:
                resp = await client.get(safe_url, headers=OREF_HEADERS)
                resp.raise_for_status()
                return parse_oref_json_bytes(resp.content)
        except (httpx.HTTPError, ValueError) as exc:
            raise OrefAlertError(
                f"{OREF_UPSTREAM_UNAVAILABLE}: failed fetching {safe_url}: {exc}",
                code=OREF_UPSTREAM_UNAVAILABLE,
                status_code=503,
            ) from exc

    async def fetch_active_alerts(self) -> tuple[list[OrefAlertV2], str]:
        """Return (active_alerts, mode) with BOM-safe parsing and optional offline fallback."""
        if not self.live_enabled:
            return [], "offline_fallback"
        try:
            payload = await self._fetch_json(self.alerts_url)
            if payload is None:
                return [], "live"
            if isinstance(payload, dict) and payload.get("data"):
                return [build_alert_from_payload(payload, source="live")], "live"
            if isinstance(payload, list):
                return [
                    build_alert_from_payload(item, source="live")
                    for item in payload
                    if isinstance(item, dict) and item.get("data")
                ], "live"
            return [], "live"
        except OrefAlertError:
            if self.offline_fallback:
                return [], "offline_fallback"
            raise

    async def fetch_history_alerts(self, limit: int = 20, *, city: str | None = None) -> tuple[list[OrefAlertV2], str]:
        """Return (history_alerts, mode) filtered before cap and grouped per (title, minute, cat) wave."""
        capped = max(1, min(int(limit), 100))
        if not self.live_enabled:
            return _mock_history_alerts()[:capped], "offline_fallback"
        needle = city.strip() if city and city.strip() != "*" else ""
        try:
            payload = await self._fetch_json(self.history_url)
            if not isinstance(payload, list):
                return [], "live"
            grouped: dict[tuple[str, str, str], dict[str, Any]] = {}
            for idx, row in enumerate(payload):
                if not isinstance(row, dict):
                    continue
                c_name = str(row.get("data") or "").strip()
                if needle and needle not in c_name and c_name not in needle:
                    continue
                cat_s = str(row.get("category") or row.get("cat") or "1").strip()
                t_s, ad = str(row.get("title") or "").strip(), str(row.get("alertDate") or datetime.now(UTC).isoformat()).strip()
                gk = (t_s, ad[:16], cat_s)
                if gk not in grouped:
                    if len(grouped) >= capped:
                        continue
                    grouped[gk] = {"id": str(row.get("id") or f"hist-{ad[:16]}-{cat_s}-{idx}"), "cat": cat_s, "title": t_s, "desc": str(row.get("desc") or "").strip(), "data": [], "alertDate": ad}
                if c_name and c_name not in grouped[gk]["data"]:
                    grouped[gk]["data"].append(c_name)
            return [build_alert_from_payload(v, source="live") for v in list(grouped.values())[:capped]], "live"
        except OrefAlertError:
            if self.offline_fallback:
                return _mock_history_alerts()[:capped], "offline_fallback"
            raise
