"""Phase 35D MCP Tool #81: vehicle_ev_ops (renewal alerts, energy cost/km, HITL insurance draft)."""

from __future__ import annotations

import logging
import os
from typing import Any
from urllib.parse import quote

import httpx

from services.israel_lifeops_service.vehicle_ev_ops import (
    compare_insurance_renewal,
    get_vehicle_status,
    log_energy_session,
)
from shared.schemas_phase35_subs import mask_pan
from shared.schemas_phase35_vehicle import (
    EnergyType,
    InsuranceQuoteDraftRequest,
    mask_israeli_id,
    mask_license_plate,
)

logger = logging.getLogger(__name__)
SUPPORTED_VEHICLE_ACTIONS: frozenset[str] = frozenset({"status", "log_cost", "compare_insurance", "propose_insurance_draft"})
_VALID_ENERGY: frozenset[str] = frozenset({"ev", "hybrid", "petrol", "diesel"})


def _mask_pii(text: str) -> str:
    return mask_license_plate(mask_israeli_id(mask_pan(text or "")))


def _err(status_code: int, error_code: str, message: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {
        "ok": False, "status_code": status_code, "error_code": error_code,
        "supported_actions": sorted(SUPPORTED_VEHICLE_ACTIONS),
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
        logger.warning("israel_lifeops_service unreachable (%s); using local vehicle_ev_ops", exc)
        return None


def vehicle_ev_ops(
    action: str = "status", tenant_id: str = "default", vehicle_id: str = "default",
    energy_type: str = "ev", distance_km: float = 0.0, energy_cost_ils: float = 0.0,
    kwh_or_liters: float = 0.0, previous_ils: float = 0.0, renewal_ils: float = 0.0,
    insurer: str = "", quote_text: str = "", target_ils: float = 0.0,
    license_plate: str = "", notes: str = "", hike_threshold_pct: float = 10.0,
) -> dict[str, Any]:
    """Track vehicle renewals and energy cost/km, compare insurance, or draft HITL quote."""
    act, tid = (action or "").strip().lower(), (tenant_id or "default").strip() or "default"
    if act not in SUPPORTED_VEHICLE_ACTIONS:
        return _err(400, "INVALID_ACTION", f"Unsupported action '{act}'.")

    if act == "status":
        remote = _http_call("GET", f"/api/v1/il/vehicle/status?tenant_id={quote(tid, safe='')}", tid)
        return {"ok": True, **remote} if remote is not None else get_vehicle_status(tenant_id=tid)

    if act == "log_cost":
        if float(distance_km) <= 0:
            return _err(400, "INVALID_DISTANCE", "distance_km must be > 0.")
        e_key = (energy_type or "ev").strip().lower()
        e_type: EnergyType = e_key if e_key in _VALID_ENERGY else "ev"  # type: ignore[assignment]
        payload = {
            "distance_km": float(distance_km), "energy_cost_ils": float(energy_cost_ils),
            "tenant_id": tid, "vehicle_id": (vehicle_id or "default").strip() or "default",
            "energy_type": e_type, "kwh_or_liters": float(kwh_or_liters),
        }
        remote = _http_call("POST", "/api/v1/il/vehicle/energy-log", tid, payload)
        if remote is not None:
            return {"ok": True, **remote}
        return {"ok": True, **log_energy_session(**payload).model_dump(mode="json")}

    if act == "compare_insurance":
        if float(previous_ils) <= 0:
            return _err(400, "INVALID_PREVIOUS_AMOUNT", "previous_ils must be > 0.")
        payload = {
            "previous_ils": float(previous_ils), "renewal_ils": float(renewal_ils),
            "insurer": _mask_pii(insurer), "quote_text": _mask_pii(quote_text),
            "tenant_id": tid, "hike_threshold_pct": float(hike_threshold_pct),
        }
        remote = _http_call("POST", "/api/v1/il/vehicle/insurance-compare", tid, payload)
        if remote is not None:
            return {"ok": True, **remote}
        return {"ok": True, **compare_insurance_renewal(**payload).model_dump(mode="json")}

    safe_insurer = _mask_pii((insurer or "Insurer").strip()) or "Insurer"
    masked_plate = mask_license_plate(license_plate)
    draft = InsuranceQuoteDraftRequest(
        insurer=safe_insurer, target_ils=max(0.0, float(target_ils)),
        previous_ils=max(0.0, float(previous_ils)), renewal_ils=max(0.0, float(renewal_ils)),
        masked_plate=masked_plate, notes=_mask_pii(notes)[:500], tenant_id=tid,
    )
    return {
        "ok": True, "tenant_id": tid, "insurer": safe_insurer, "masked_plate": masked_plate,
        "approval_action": "car_insurance_quote_draft", "risk_level": "MEDIUM", "ttl_seconds": 900,
        "hitl_required": True, "executed": False, "allow_auto_approve": False,
        "draft_payload": draft.model_dump(mode="json"),
    }


__all__ = ["SUPPORTED_VEHICLE_ACTIONS", "vehicle_ev_ops"]
