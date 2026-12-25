"""Phase 35B: Specialist Agent #41 — TravelDealOpsAgent (Read-Only, auto_booking=False)."""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from typing import Any
from urllib.parse import quote, urlparse

import httpx
from agno.agent import Agent
from agno.models.google import Gemini

from services.ops_agent_service import guardrails as _g
from shared import schemas_phase35_travel as _st

TRAVEL_TLV_DOMAIN_KEYWORDS: tuple[str, ...] = (
    "נתב\"ג", "נתבג", "טיסות", "טיסה", "דיל טיסה", "מחיר טיסה", "רשימת אריזה",
    "אריזה", "מזוודה", "מעקב טיסה", "tlv", "ben gurion", "flight deal", "packing list", "baggage", "trip radar", "/trip",
)
_GUARD = _g.AgentGuardrails()
_BASE_PACK = (("Passport", "Phone charger", "Travel insurance", "Credit card"), ("דרכון", "מטען", "ביטוח נסיעות", "כרטיס אשראי"))
_SEASONS: dict[_st.TravelSeason, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "winter": (("Warm coat", "Thermal layers", "Umbrella"), ("מעיל חם", "ביגוד תרמי", "מטריה")),
    "summer": (("Sunscreen", "Sunglasses", "Light clothes"), ("קרם הגנה", "משקפי שמש", "בגדים קלים")),
    "spring": (("Light jacket", "Comfortable shoes"), ("ז'קט קל", "נעליים נוחות")),
    "autumn": (("Sweater", "Rain jacket"), ("סוודר", "מעיל גשם")),
}


def _safe_url(url: str) -> str:
    p = urlparse(url or "")
    return url if p.scheme == "https" and (p.hostname or "").lower() in _st.ALLOWED_BOOKING_HOSTS else "https://www.google.com/travel/flights"


def _wrap(payload: Any) -> str:
    dec = _GUARD.check_untrusted_data(json.dumps(payload, ensure_ascii=False, default=str), source="tlv_travel")
    return dec.sanitized_text if dec.allowed else _g.wrap_untrusted_data(f"[BLOCKED_TRAVEL:{dec.reason}]", source="tlv_travel")


def _http(method: str, path: str, body: dict[str, Any] | None, tid: str) -> dict[str, Any] | None:
    if os.getenv("ISRAEL_LIFEOPS_ENABLED", "false").strip().lower() not in {"1", "true", "yes"}:
        return None
    base = os.getenv("ISRAEL_LIFEOPS_SERVICE_URL", "").strip()
    if not base:
        return None
    try:
        hdr = {"X-Tenant-ID": tid}
        with httpx.Client(timeout=max(0.5, min(float(os.getenv("IL_HTTP_TIMEOUT_SECONDS", "5.0")), 15.0))) as c:
            url = f"{base.rstrip('/')}{path}"
            r = c.post(url, json=body, headers=hdr) if method == "POST" else c.get(url, headers=hdr)
            r.raise_for_status()
            return r.json() if isinstance(r.json(), dict) else None
    except Exception:
        return None


def travel_tlv_search_tool(
    destination: str, origin: str = "TLV", base_usd: float = 0.0,
    baggage_usd: float = 0.0, fx_rate: float = 3.70, target_ils: float | None = None, tenant_id: str = "default",
) -> str:
    """Read-Only: compute door-to-door TLV flight cost in ILS (fare + baggage + FX). auto_booking=False."""
    tid = (tenant_id or "default").strip() or "default"
    body = {"destination": destination, "origin": origin, "base_usd": base_usd, "baggage_usd": baggage_usd, "fx_rate": fx_rate, "target_ils": target_ils, "tenant_id": tid}
    if (rem := _http("POST", "/api/v1/il/travel/search", body, tid)) is not None:
        return _wrap({**rem, "read_only": True, "auto_booking": False})
    total = round((max(0.0, base_usd) + max(0.0, baggage_usd)) * max(0.01, fx_rate), 2)
    below = target_ils is not None and total <= target_ils
    offer = _st.TLVFlightOffer(origin=origin.upper(), destination=destination.upper(), airline="Offline Estimate", base_usd=base_usd, baggage_usd=baggage_usd, fx_rate=fx_rate, total_ils=total, booking_url=_safe_url("https://www.google.com/travel/flights"), below_target=below, tenant_id=tid)
    resp = _st.TLVSearchResponse(origin=origin.upper(), destination=destination.upper(), tenant_id=tid, base_usd=base_usd, baggage_usd=baggage_usd, fx_rate=fx_rate, total_ils=total, offers=[offer], price_drop_alert=below, summary_he=f"עלות דלת-לדלת {origin.upper()}->{destination.upper()}: ₪{total:.2f}.", read_only=True, auto_booking=False)
    return _wrap(resp.model_dump(mode="json"))


def travel_tlv_watch_tool(destination: str, target_ils: float, origin: str = "TLV", tenant_id: str = "default") -> str:
    """Create a tenant-isolated TLV route watch (read-only, auto_booking=False)."""
    tid = (tenant_id or "default").strip() or "default"
    if (rem := _http("POST", "/api/v1/il/travel/watches", {"destination": destination, "target_ils": target_ils, "origin": origin, "tenant_id": tid}, tid)) is not None:
        return _wrap({**rem, "read_only": True, "auto_booking": False})
    w = _st.TLVRouteWatch(watch_id="offline", tenant_id=tid, origin=origin.upper(), destination=destination.upper(), target_ils=target_ils)
    return _wrap({**w.model_dump(mode="json"), "read_only": True, "auto_booking": False, "offline_fallback": True})


def travel_tlv_list_watches_tool(tenant_id: str = "default") -> str:
    """Read-Only: list active TLV flight price watches for tenant_id."""
    tid = (tenant_id or "default").strip() or "default"
    if (rem := _http("GET", f"/api/v1/il/travel/watches?tenant_id={quote(tid, safe='')}", None, tid)) is not None:
        return _wrap({**rem, "read_only": True, "auto_booking": False})
    return _wrap({"tenant_id": tid, "watches": [], "read_only": True, "auto_booking": False, "offline_fallback": True})


def travel_tlv_packing_list_tool(destination: str, days: int = 4, season: _st.TravelSeason = "summer", tenant_id: str = "default") -> str:
    """Read-Only: generate a deterministic packing checklist for the trip."""
    en_s, he_s = _SEASONS.get(season, _SEASONS["summer"])
    resp = _st.TLVPackingListResponse(destination=destination, days=max(1, min(days, 90)), season=season, tenant_id=(tenant_id or "default").strip() or "default", items=[*_BASE_PACK[0], f"{days}x outfits", *en_s], items_he=[*_BASE_PACK[1], f"{days} סטים של בגדים", *he_s], read_only=True, auto_booking=False)
    return _wrap(resp.model_dump(mode="json"))


def build_travel_deal_ops_agent(model: Gemini) -> Agent:
    """Build specialist agent #41: TravelDealOpsAgent (strictly Read-Only)."""
    return Agent(
        name="TravelDealOpsAgent", role="TLV flight deal analyst computing door-to-door ILS cost and packing checklists", model=model,
        tools=[travel_tlv_search_tool, travel_tlv_watch_tool, travel_tlv_list_watches_tool, travel_tlv_packing_list_tool],
        instructions=["Compute true door-to-door TLV flight cost in ILS (fare + baggage + FX).", "STRICTLY Read-Only: auto_booking=False and allowlisted https URLs only.", _g.UNTRUSTED_DATA_SYSTEM_RULE, "Respond concisely in Hebrew RTL-friendly formatting."],
        markdown=True,
    )


def build_travel_tlv_domain_agents(domain: str, make_model: Callable[[], Gemini]) -> list[Agent]:
    """Return TravelDealOpsAgent when domain_router selects 'lifestyle' or 'israel_lifeops'."""
    return [build_travel_deal_ops_agent(make_model())] if domain in ("lifestyle", "israel_lifeops") else []


__all__ = ["TRAVEL_TLV_DOMAIN_KEYWORDS", "build_travel_deal_ops_agent", "build_travel_tlv_domain_agents", "travel_tlv_list_watches_tool", "travel_tlv_packing_list_tool", "travel_tlv_search_tool", "travel_tlv_watch_tool"]
