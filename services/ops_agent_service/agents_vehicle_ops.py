"""Phase 35D: Specialist Agent #42 — VehicleOpsAgent (EV/vehicle ops, plate masking, HITL insurance draft)."""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from typing import Any
from urllib.parse import quote

import httpx
from agno.agent import Agent
from agno.models.google import Gemini

from services.ops_agent_service import guardrails as _g
from shared import schemas_phase35_vehicle as _sv
from shared.schemas_phase35_subs import mask_pan

VEHICLE_OPS_DOMAIN_KEYWORDS: tuple[str, ...] = (
    "רכב", "אוטו", "טסט", "ביטוח רכב", "טעינה", "רכב חשמלי", "ק\"מ", "דלק",
    "טיפול תקופתי", "אגרת רישוי", "vehicle", "car insurance", "ev charging", "odometer", "cost per km", "car test", "/car",
)
_GUARD = _g.AgentGuardrails()


def _mask(text: str) -> str:
    return _sv.mask_license_plate(_sv.mask_israeli_id(mask_pan(text or "")))


def _wrap(payload: Any, source: str = "vehicle_ops") -> str:
    dec = _GUARD.check_untrusted_data(_mask(json.dumps(payload, ensure_ascii=False, default=str)), source=source)
    return dec.sanitized_text if dec.allowed else _g.wrap_untrusted_data(f"[BLOCKED_VEHICLE:{dec.reason}]", source=source)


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


def vehicle_status_tool(tenant_id: str = "default") -> str:
    """Read-Only: get vehicle status, renewal countdowns (30/14/7d), and cost/km in ILS."""
    tid = (tenant_id or "default").strip() or "default"
    if (rem := _http("GET", f"/api/v1/il/vehicle/status?tenant_id={quote(tid, safe='')}", None, tid)) is not None:
        return _wrap(rem)
    return _wrap({"tenant_id": tid, "vehicles": [], "alerts": [], "cost_per_km_ils": 0.0, "read_only": True, "offline_fallback": True})


def vehicle_log_cost_tool(distance_km: float, energy_cost_ils: float, energy_type: _sv.EnergyType = "ev", kwh_or_liters: float = 0.0, tenant_id: str = "default") -> str:
    """Log an EV charging or fuel session and return cost per km in ILS."""
    tid = (tenant_id or "default").strip() or "default"
    body = {"distance_km": distance_km, "energy_cost_ils": energy_cost_ils, "energy_type": energy_type, "kwh_or_liters": kwh_or_liters, "tenant_id": tid}
    if (rem := _http("POST", "/api/v1/il/vehicle/energy-log", body, tid)) is not None:
        return _wrap(rem)
    return _wrap({**body, "cost_per_km_ils": round(energy_cost_ils / distance_km, 4) if distance_km > 0 else 0.0, "offline_fallback": True})


def vehicle_compare_insurance_tool(
    previous_ils: float, renewal_ils: float, insurer: str = "", quote_text: str = "",
    tenant_id: str = "default", hike_threshold_pct: float = 10.0,
) -> str:
    """Read-Only: compare renewal quote vs prior policy and flag >10% hikes."""
    tid = (tenant_id or "default").strip() or "default"
    body = {"previous_ils": previous_ils, "renewal_ils": renewal_ils, "insurer": insurer, "quote_text": _mask(quote_text), "tenant_id": tid, "hike_threshold_pct": hike_threshold_pct}
    if (rem := _http("POST", "/api/v1/il/vehicle/insurance-compare", body, tid)) is not None:
        return _wrap(rem, source="insurance_quote")
    delta = round(renewal_ils - previous_ils, 2)
    pct = round((delta / previous_ils) * 100.0, 2) if previous_ils > 0 else 0.0
    alert = pct > hike_threshold_pct
    res = _sv.InsuranceComparisonResult(
        tenant_id=tid, insurer=insurer, previous_ils=previous_ils, renewal_ils=renewal_ils, delta_ils=delta, hike_pct=pct, hike_alert=alert,
        masked_quote_excerpt=_mask(quote_text)[:400], summary_he=f"השוואת ביטוח {insurer or 'כללי'}: {pct:+.1f}% (₪{delta:+.2f}){' ⚠️ התייקרות!' if alert else ''}.", read_only=True,
    )
    return _wrap(res.model_dump(mode="json"), source="insurance_quote")


def vehicle_insurance_draft_tool(
    insurer: str, target_ils: float = 0.0, previous_ils: float = 0.0, renewal_ils: float = 0.0,
    plate: str = "", notes: str = "", tenant_id: str = "default",
) -> str:
    """HITL-gated: propose a car insurance counter-quote draft (never auto-sends)."""
    return json.dumps({
        "ok": True, "insurer": insurer.strip(), "target_ils": target_ils, "previous_ils": previous_ils,
        "renewal_ils": renewal_ils, "masked_plate": _sv.mask_license_plate(plate), "notes": _mask(notes),
        "tenant_id": (tenant_id or "default").strip() or "default", "hitl_required": True, "executed": False,
        "allow_auto_approve": False, "approval_action": "car_insurance_quote_draft", "risk_level": "MEDIUM",
    }, ensure_ascii=False)


def build_vehicle_ops_agent(model: Gemini) -> Agent:
    """Build specialist agent #42: VehicleOpsAgent."""
    return Agent(
        name="VehicleOpsAgent", role="Israeli vehicle and EV maintenance ops tracking renewals, cost/km, and insurance hikes", model=model,
        tools=[vehicle_status_tool, vehicle_log_cost_tool, vehicle_compare_insurance_tool, vehicle_insurance_draft_tool],
        instructions=["Track Israeli vehicle/EV renewals (30/14/7d), cost/km in ILS, and insurance hikes (>10%).", "Always mask license plates, Israeli IDs, and PANs.", "HITL-gated: insurance drafts MUST use car_insurance_quote_draft.", _g.UNTRUSTED_DATA_SYSTEM_RULE, "Respond concisely in Hebrew RTL-friendly formatting."],
        markdown=True,
    )


def build_vehicle_ops_domain_agents(domain: str, make_model: Callable[[], Gemini]) -> list[Agent]:
    """Return VehicleOpsAgent when domain_router selects 'israel_lifeops'."""
    return [build_vehicle_ops_agent(make_model())] if domain == "israel_lifeops" else []


__all__ = ["VEHICLE_OPS_DOMAIN_KEYWORDS", "build_vehicle_ops_agent", "build_vehicle_ops_domain_agents", "vehicle_compare_insurance_tool", "vehicle_insurance_draft_tool", "vehicle_log_cost_tool", "vehicle_status_tool"]
