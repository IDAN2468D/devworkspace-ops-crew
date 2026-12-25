"""Phase 35B MCP Tool #79: tlv_travel_deal_radar (Read-Only, auto_booking=False)."""

from __future__ import annotations

import logging
import os
from typing import Any
from urllib.parse import quote

import httpx

from services.israel_lifeops_service.travel_tlv_radar import (
    add_route_watch,
    build_packing_checklist,
    list_watches,
    search_tlv_deals,
)
from shared.schemas_phase35_travel import TravelSeason

logger = logging.getLogger(__name__)
SUPPORTED_TRAVEL_ACTIONS: frozenset[str] = frozenset({"search", "watch", "list_watches", "packing_list"})
_VALID_SEASONS: frozenset[str] = frozenset({"spring", "summer", "autumn", "winter"})
_RO: dict[str, Any] = {"read_only": True, "auto_booking": False}


def _err(status_code: int, error_code: str, message: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {
        "ok": False, "status_code": status_code, "error_code": error_code,
        "supported_actions": sorted(SUPPORTED_TRAVEL_ACTIONS), **_RO,
    }
    if message:
        out["error"] = message
    return out


def _http_call(method: str, path: str, tenant_id: str, json_body: dict[str, Any] | None = None) -> dict[str, Any] | None:
    enabled = os.getenv("ISRAEL_LIFEOPS_ENABLED", "false").strip().lower() in {"1", "true", "yes"}
    base_url = os.getenv("ISRAEL_LIFEOPS_SERVICE_URL", "").strip().rstrip("/")
    if not (enabled and base_url):
        return None
    timeout = max(0.5, min(float(os.getenv("IL_HTTP_TIMEOUT_SECONDS", "5.0")), 15.0))
    try:
        with httpx.Client(timeout=timeout) as client:
            resp = client.request(method, f"{base_url}{path}", json=json_body, headers={"X-Tenant-Id": tenant_id, "X-Tenant-ID": tenant_id})
            resp.raise_for_status()
            data = resp.json()
            return data if isinstance(data, dict) else None
    except httpx.HTTPError as exc:
        logger.warning("israel_lifeops_service unreachable (%s); using local travel_tlv_radar", exc)
        return None


def tlv_travel_deal_radar(
    action: str = "search", destination: str = "", origin: str = "TLV",
    base_usd: float = 0.0, baggage_usd: float = 0.0, fx_rate: float = 3.70,
    target_ils: float | None = None, days: int = 4, season: str = "summer", tenant_id: str = "default",
) -> dict[str, Any]:
    """Compare read-only TLV flights, manage route watches, or build packing lists."""
    act, tid = (action or "").strip().lower(), (tenant_id or "default").strip() or "default"
    if act not in SUPPORTED_TRAVEL_ACTIONS:
        return _err(400, "INVALID_ACTION", f"Unsupported action '{act}'. No auto-booking is allowed.")

    if act == "search":
        dest = (destination or "").strip().upper()
        if not dest:
            return _err(400, "MISSING_DESTINATION", "destination is required for search.")
        payload = {
            "destination": dest, "origin": (origin or "TLV").strip().upper(),
            "base_usd": float(base_usd), "baggage_usd": float(baggage_usd), "fx_rate": float(fx_rate),
            "target_ils": float(target_ils) if target_ils is not None else None, "tenant_id": tid,
        }
        remote = _http_call("POST", "/api/v1/il/travel/search", tid, payload)
        if remote is not None:
            return {**remote, "ok": True, **_RO}
        res = search_tlv_deals(**payload)
        return {"ok": True, **res.model_dump(mode="json"), **_RO}

    if act == "watch":
        dest = (destination or "").strip().upper()
        if not dest or target_ils is None or float(target_ils) <= 0:
            return _err(400, "INVALID_WATCH_PARAMS", "destination and target_ils > 0 are required.")
        payload = {"destination": dest, "origin": (origin or "TLV").strip().upper(), "target_ils": float(target_ils), "tenant_id": tid}
        remote = _http_call("POST", "/api/v1/il/travel/watches", tid, payload)
        if remote is not None:
            return {**remote, "ok": True, **_RO}
        watch = add_route_watch(dest, float(target_ils), tenant_id=tid, origin=payload["origin"])
        return {"ok": True, "watch": watch.model_dump(mode="json"), **_RO}

    if act == "list_watches":
        remote = _http_call("GET", f"/api/v1/il/travel/watches?tenant_id={quote(tid, safe='')}", tid)
        if remote is not None:
            return {**remote, "ok": True, **_RO}
        watches = list_watches(tenant_id=tid)
        return {"ok": True, "tenant_id": tid, "watches": [w.model_dump(mode="json") for w in watches], "count": len(watches), **_RO}

    dest = (destination or "").strip()
    if not dest:
        return _err(400, "MISSING_DESTINATION", "destination is required for packing_list.")
    s_key = (season or "summer").strip().lower()
    valid_season: TravelSeason = s_key if s_key in _VALID_SEASONS else "summer"  # type: ignore[assignment]
    payload = {"destination": dest, "days": max(1, min(int(days), 90)), "season": valid_season, "tenant_id": tid}
    remote = _http_call("POST", "/api/v1/il/travel/packing-list", tid, payload)
    if remote is not None:
        return {**remote, "ok": True, **_RO}
    packing = build_packing_checklist(**payload)
    return {"ok": True, **packing.model_dump(mode="json"), **_RO}


__all__ = ["SUPPORTED_TRAVEL_ACTIONS", "tlv_travel_deal_radar"]
