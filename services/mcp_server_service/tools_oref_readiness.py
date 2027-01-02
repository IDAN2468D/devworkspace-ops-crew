"""Phase 48A MCP Tool #93: oref_shelter_readiness_ops (kit, expiry, shelters, HITL v2)."""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import quote, urlsplit
from uuid import uuid4

from services.israel_lifeops_service.shelters_il import _OFFLINE_SHELTERS, _normalize_city
from services.mcp_server_service.oref_readiness_store import OrefReadinessStore
from shared.rbac_phase48a_oref import PHASE48A_OREF_WRITE_ROLES
from shared.schemas_phase48a_oref import (
    FORBIDDEN,
    OREF_KIT_MUTATE_ACTION,
    OREF_READINESS_READ_ACTIONS,
    OREF_READINESS_WRITE_ACTIONS,
    OREF_SHELTER_REPORT_ACTION,
    OREF_V4_DISCLAIMER,
    OREF_V4_INVALID_INPUT,
    OREF_V4_TENANT_REQUIRED,
    OrefReadinessResult,
    OrefV4Error,
    mask_pii_text,
    wrap_untrusted_oref_v4a,
)

OREF_READINESS_ALLOWED_ACTIONS: frozenset[str] = OREF_READINESS_READ_ACTIONS | OREF_READINESS_WRITE_ACTIONS
MAX_READINESS_HITL_PROPOSALS = 500
OREF_READINESS_HITL_PROPOSALS: list[dict[str, Any]] = []
_ALLOWED_NAV_HOSTS: frozenset[str] = frozenset({"www.google.com", "waze.com"})
_SHELTER_META: dict[str, tuple[str, int, int]] = {
    "shl-tlv-001": ("public_shelter", 80, -2), "shl-tlv-002": ("public_shelter", 120, -2),
    "shl-tlv-003": ("parking_lot", 300, -3), "shl-rlz-001": ("public_shelter", 90, -2),
    "shl-rlz-002": ("community_mamad", 60, -1), "shl-jlm-001": ("public_shelter", 150, -2),
    "shl-jlm-002": ("public_shelter", 70, -1), "shl-hfa-001": ("public_shelter", 100, -2),
    "shl-bsh-001": ("public_shelter", 110, -2), "shl-ash-001": ("public_shelter", 85, -1),
    "shl-sdr-001": ("community_mamad", 120, 0), "shl-ksh-001": ("public_shelter", 65, -2),
}
_DEFAULT_STORE = OrefReadinessStore()


def get_readiness_store() -> OrefReadinessStore: return _DEFAULT_STORE


def reset_oref_readiness_state(*, seed: bool = True) -> None:
    _DEFAULT_STORE.reset(seed=seed)
    OREF_READINESS_HITL_PROPOSALS.clear()


def _err(status_code: int, code: str, message: str, *, action: str, tenant_id: str = "") -> dict[str, Any]:
    safe_msg = mask_pii_text(message)
    return OrefReadinessResult(
        ok=False, action=action, tenant_id=tenant_id, status_code=status_code, error_code=code,
        read_only=action in OREF_READINESS_READ_ACTIONS, executed_write=False,
        message=safe_msg, untrusted_data=wrap_untrusted_oref_v4a(safe_msg), safety_disclaimer=OREF_V4_DISCLAIMER,
    ).model_dump(mode="json")


def _safe_nav_url(url: str) -> str:
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower()
    return url if parsed.scheme == "https" and host in _ALLOWED_NAV_HOSTS and not (parsed.username or parsed.password) else ""


def _find_shelters(city: str, accessible_only: bool, min_capacity: int) -> list[dict[str, Any]]:
    norm, min_cap, out = _normalize_city(city), max(0, int(min_capacity)), []
    for raw in _OFFLINE_SHELTERS:
        if norm and norm not in raw["city"] and raw["city"] not in norm:
            continue
        s_type, capacity, deepest = _SHELTER_META.get(str(raw["id"]), ("public_shelter", 50, -1))
        accessible = bool(raw.get("accessible", False))
        if (accessible_only and not accessible) or capacity < min_cap:
            continue
        lat, lng = float(raw["lat"]), float(raw["lng"])
        ll = quote(f"{lat},{lng}")
        out.append({
            "id": str(raw["id"]), "name": str(raw["name"]), "city": str(raw["city"]),
            "address": str(raw.get("address") or ""), "lat": lat, "lng": lng,
            "accessible": accessible, "shelter_type": s_type, "capacity": capacity, "deepest_floor": deepest,
            "navigation_urls": {"google_maps": _safe_nav_url(f"https://www.google.com/maps/search/?api=1&query={ll}"), "waze": _safe_nav_url(f"https://waze.com/ul?ll={ll}&navigate=yes")},
        })
    return out


def oref_shelter_readiness_ops(
    action: str = "kit_summary",
    tenant_id: str = "default",
    city: str = "ראשון לציון",
    accessible_only: bool = False,
    min_capacity: int = 0,
    shelter_id: str = "",
    item_name: str = "",
    quantity: int = 1,
    expires_on: str | None = None,
    status: str = "operational",
    note: str = "",
    caller_role: str = "viewer",
    *,
    store: OrefReadinessStore | None = None,
    as_of: str | None = None,
) -> dict[str, Any]:
    """MCP Tool #93: Emergency kit inventory, expiry alerts, accessible shelters, and HITL v2."""
    act, role, tid = (action or "").strip().lower(), (caller_role or "viewer").strip().lower(), (tenant_id or "").strip()
    if act not in OREF_READINESS_ALLOWED_ACTIONS:
        return _err(400, OREF_V4_INVALID_INPUT, f"Unsupported action '{act}'.", action=act, tenant_id=tid)
    if not tid:
        return _err(400, OREF_V4_TENANT_REQUIRED, "tenant_id is required.", action=act)
    active_store = store or _DEFAULT_STORE
    try:
        if act in ("kit_summary", "kit_expiring"):
            items, exp = active_store.list_items(tid), active_store.get_expiring(tid, as_of=as_of)
            buckets = {k: exp[k] for k in ("urgent_3d", "soon_14d", "upcoming_30d")}
            payload = {"items": items, "expiring": buckets, "readiness_score": exp["readiness_score"]}
            return OrefReadinessResult(
                ok=True, action=act, tenant_id=tid, read_only=True, executed_write=False,
                items=items if act == "kit_summary" else [], expiring=buckets, readiness_score=int(exp["readiness_score"]),
                untrusted_data=wrap_untrusted_oref_v4a(json.dumps(payload, ensure_ascii=False)), safety_disclaimer=OREF_V4_DISCLAIMER,
            ).model_dump(mode="json")

        if act == "find_accessible_shelters":
            shelters = _find_shelters(mask_pii_text(city), bool(accessible_only), int(min_capacity))
            return OrefReadinessResult(
                ok=True, action=act, tenant_id=tid, read_only=True, executed_write=False, shelters=shelters,
                untrusted_data=wrap_untrusted_oref_v4a(json.dumps(shelters, ensure_ascii=False)), safety_disclaimer=OREF_V4_DISCLAIMER,
            ).model_dump(mode="json")

        if role not in PHASE48A_OREF_WRITE_ROLES:
            return _err(403, FORBIDDEN, f"{act} requires operator, developer, or admin role.", action=act, tenant_id=tid)
        safe_note = mask_pii_text(note)[:256]
        if act == "propose_kit_update":
            clean_item = mask_pii_text(item_name)[:128]
            if not clean_item:
                return _err(400, OREF_V4_INVALID_INPUT, "item_name is required for propose_kit_update.", action=act, tenant_id=tid)
            hitl_action, prop_id, qty = OREF_KIT_MUTATE_ACTION, f"orefkit_{uuid4().hex[:10]}", max(0, int(quantity))
            preview = {"proposal_id": prop_id, "tenant_id": tid, "item_name": clean_item, "quantity": qty, "expires_on": expires_on, "note": safe_note, "ttl_seconds": 900, "summary": f"עדכון פריט חירום '{clean_item}' (כמות {qty}) — ממתין לאישור HITL"}
        else:
            clean_sid = mask_pii_text(shelter_id)[:128]
            if not clean_sid:
                return _err(400, OREF_V4_INVALID_INPUT, "shelter_id is required for propose_shelter_report.", action=act, tenant_id=tid)
            hitl_action, prop_id, clean_st = OREF_SHELTER_REPORT_ACTION, f"orefshr_{uuid4().hex[:10]}", mask_pii_text(status)[:64] or "operational"
            preview = {"proposal_id": prop_id, "tenant_id": tid, "shelter_id": clean_sid, "status": clean_st, "note": safe_note, "ttl_seconds": 900, "summary": f"דיווח מצב מקלט '{clean_sid}' ({clean_st}) — ממתין לאישור HITL"}

        res = OrefReadinessResult(
            ok=True, action=act, tenant_id=tid, status_code=200, read_only=False, executed_write=False,
            risk_level="MEDIUM", hitl_action_type=hitl_action, allow_auto_approve=False, dry_run_preview=preview,
            message="pending_hitl", untrusted_data=wrap_untrusted_oref_v4a(json.dumps(preview, ensure_ascii=False)), safety_disclaimer=OREF_V4_DISCLAIMER,
        ).model_dump(mode="json")
        OREF_READINESS_HITL_PROPOSALS.append(res)
        if len(OREF_READINESS_HITL_PROPOSALS) > MAX_READINESS_HITL_PROPOSALS:
            del OREF_READINESS_HITL_PROPOSALS[:-MAX_READINESS_HITL_PROPOSALS]
        return res
    except OrefV4Error as exc:
        return _err(exc.status_code, exc.code, str(exc), action=act, tenant_id=tid)


__all__ = ["MAX_READINESS_HITL_PROPOSALS", "OREF_READINESS_ALLOWED_ACTIONS", "OREF_READINESS_HITL_PROPOSALS", "get_readiness_store", "oref_shelter_readiness_ops", "reset_oref_readiness_state"]
