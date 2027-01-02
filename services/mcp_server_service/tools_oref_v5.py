"""Phase 49 MCP Tools #97-#98: oref_drill_chaos_ops & oref_route_shield_ops."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any
from uuid import uuid4

from shared.oref_drill_chaos import (
    DRILL_BANNER,
    SCENARIOS,
    get_drill_report,
    list_scenarios,
    run_dry_drill,
)
from shared.oref_route_shield import (
    detect_dead_zones,
    evaluate_route_shields,
    voice_driving_cue,
)
from shared.schemas_phase48a_oref import (
    FORBIDDEN,
    OREF_V4_DISCLAIMER,
    OREF_V4_INVALID_INPUT,
    OREF_V4_TENANT_REQUIRED,
    mask_pii_text,
    wrap_untrusted_oref_v4a,
)

OREF_LIVE_DRILL_ACTION = "oref_live_drill"
OREF_LIVE_DRILL_RISK_LEVEL = "HIGH"
OREF_LIVE_DRILL_TTL_SECONDS = 600
OREF_V5_WRITE_ROLES: frozenset[str] = frozenset({"operator", "developer", "admin"})
OREF_DRILL_READ_ACTIONS: frozenset[str] = frozenset({"list_scenarios", "run_dry_drill", "get_drill_report"})
OREF_DRILL_WRITE_ACTIONS: frozenset[str] = frozenset({"propose_live_drill"})
OREF_DRILL_ALLOWED_ACTIONS: frozenset[str] = OREF_DRILL_READ_ACTIONS | OREF_DRILL_WRITE_ACTIONS
OREF_ROUTE_ALLOWED_ACTIONS: frozenset[str] = frozenset({"evaluate_route_shields", "detect_dead_zones", "voice_driving_cue"})

MAX_DRILL_HITL_PROPOSALS = 500
OREF_DRILL_HITL_PROPOSALS: list[dict[str, Any]] = []


def reset_oref_v5_state() -> None:
    """Clear in-memory Phase 49 HITL drill proposals (tests only)."""
    OREF_DRILL_HITL_PROPOSALS.clear()


def _wrap(payload: dict[str, Any]) -> str:
    return wrap_untrusted_oref_v4a(json.dumps(payload, ensure_ascii=False))


def _err(
    status_code: int, code: str, message: str, *, action: str, tenant_id: str = "", drill_flags: bool = False,
) -> dict[str, Any]:
    safe_msg = mask_pii_text(message)
    out: dict[str, Any] = {
        "ok": False, "action": action, "tenant_id": tenant_id,
        "status_code": status_code, "error_code": code,
        "read_only": action not in OREF_DRILL_WRITE_ACTIONS, "executed_write": False,
        "message": safe_msg, "untrusted_data": wrap_untrusted_oref_v4a(safe_msg),
        "safety_disclaimer": OREF_V4_DISCLAIMER,
    }
    if drill_flags:
        out.update({"is_drill": True, "drill_banner": DRILL_BANNER, "executed_live_alert": False})
    return out


def _record_drill_proposal(entry: dict[str, Any]) -> dict[str, Any]:
    OREF_DRILL_HITL_PROPOSALS.append(entry)
    if len(OREF_DRILL_HITL_PROPOSALS) > MAX_DRILL_HITL_PROPOSALS:
        del OREF_DRILL_HITL_PROPOSALS[:-MAX_DRILL_HITL_PROPOSALS]
    return entry


def oref_drill_chaos_ops(
    action: str = "list_scenarios",
    scenario: str = "standard_y_r_g",
    sla_ms: int | float = 1500,
    report_id: str | None = None,
    tenant_id: str = "default",
    reason: str = "",
    caller_role: str = "viewer",
) -> dict[str, Any]:
    """MCP Tool #97: Dry-run Oref chaos drills, SLA reports, and HITL v2 live-drill proposals."""
    act = (action or "").strip().lower()
    role = (caller_role or "viewer").strip().lower()
    tid = (tenant_id or "").strip()
    if act not in OREF_DRILL_ALLOWED_ACTIONS:
        return _err(400, OREF_V4_INVALID_INPUT, f"Unsupported action '{act}'.", action=act, tenant_id=tid, drill_flags=True)
    if not tid:
        return _err(400, OREF_V4_TENANT_REQUIRED, "tenant_id is required.", action=act, drill_flags=True)

    if act == "list_scenarios":
        data = list_scenarios()
        return {
            **data, "action": act, "tenant_id": tid, "status_code": 200,
            "read_only": True, "executed_write": False,
            "untrusted_data": _wrap(data), "safety_disclaimer": OREF_V4_DISCLAIMER,
        }

    if act == "run_dry_drill":
        scen = (scenario or "").strip().lower()
        res = run_dry_drill(scenario=scen, sla_ms=sla_ms, tenant_id=tid)
        if not res.get("ok"):
            return _err(400, OREF_V4_INVALID_INPUT, str(res.get("error") or f"Unknown scenario '{scen}'."), action=act, tenant_id=tid, drill_flags=True)
        return {
            **res, "action": act, "tenant_id": tid, "status_code": 200,
            "read_only": True, "executed_write": False,
            "untrusted_data": _wrap(res), "safety_disclaimer": res.get("safety_disclaimer") or OREF_V4_DISCLAIMER,
        }

    if act == "get_drill_report":
        res = get_drill_report(report_id=(report_id or "").strip() or None)
        if not res.get("ok"):
            return _err(404, OREF_V4_INVALID_INPUT, str(res.get("error") or "Drill report not found."), action=act, tenant_id=tid, drill_flags=True)
        return {
            **res, "action": act, "tenant_id": tid, "status_code": 200,
            "read_only": True, "executed_write": False,
            "untrusted_data": _wrap(res), "safety_disclaimer": res.get("safety_disclaimer") or OREF_V4_DISCLAIMER,
        }

    if role not in OREF_V5_WRITE_ROLES:
        return _err(403, FORBIDDEN, "propose_live_drill requires operator, developer, or admin role.", action=act, tenant_id=tid, drill_flags=True)
    scen = (scenario or "").strip().lower()
    if scen not in SCENARIOS:
        return _err(400, OREF_V4_INVALID_INPUT, f"Unknown drill scenario '{scen}'.", action=act, tenant_id=tid, drill_flags=True)

    safe_reason = mask_pii_text(reason)[:512]
    prop_id = f"orefdrl_{uuid4().hex[:10]}"
    preview = {
        "proposal_id": prop_id, "tenant_id": tid, "scenario": scen,
        "sla_ms": sla_ms, "reason": safe_reason, "ttl_seconds": OREF_LIVE_DRILL_TTL_SECONDS,
        "is_drill": True, "drill_banner": DRILL_BANNER,
        "draft_message_he": f"{DRILL_BANNER}: הצעה להרצת תרגיל חי בתרחיש '{scen}' (דורש אישור אנושי HIGH).",
        "summary": f"הצעת תרגיל חי '{scen}' — ממתין לאישור HITL HIGH",
    }
    return _record_drill_proposal({
        "ok": True, "action": act, "tenant_id": tid, "status_code": 200,
        "read_only": False, "executed_write": False, "executed_live_alert": False,
        "is_drill": True, "drill_banner": DRILL_BANNER,
        "action_type": OREF_LIVE_DRILL_ACTION, "hitl_action_type": OREF_LIVE_DRILL_ACTION,
        "risk_level": OREF_LIVE_DRILL_RISK_LEVEL, "ttl_seconds": OREF_LIVE_DRILL_TTL_SECONDS,
        "allow_auto_approve": False, "dry_run_preview": preview, "message": "pending_hitl",
        "untrusted_data": _wrap(preview), "safety_disclaimer": OREF_V4_DISCLAIMER,
    })


def oref_route_shield_ops(
    action: str = "evaluate_route_shields",
    heading_deg: float = 0.0,
    waypoints: Sequence[Any] | None = None,
    shelters: Sequence[dict[str, Any]] | None = None,
    origin: Any = None,
    max_gap_m: float = 1200.0,
    max_distance_m: float | None = None,
    shield_result: dict[str, Any] | None = None,
    tenant_id: str = "default",
) -> dict[str, Any]:
    """MCP Tool #98: Forward-heading route shelters, highway dead zones, and hands-free cues."""
    act = (action or "").strip().lower()
    tid = (tenant_id or "").strip()
    if act not in OREF_ROUTE_ALLOWED_ACTIONS:
        return _err(400, OREF_V4_INVALID_INPUT, f"Unsupported action '{act}'.", action=act, tenant_id=tid)
    if not tid:
        return _err(400, OREF_V4_TENANT_REQUIRED, "tenant_id is required.", action=act)

    wp = list(waypoints) if waypoints is not None else []
    try:
        if act == "evaluate_route_shields":
            res = evaluate_route_shields(heading_deg=heading_deg, waypoints=wp, shelters=shelters, origin=origin, max_distance_m=max_distance_m)
        elif act == "detect_dead_zones":
            res = detect_dead_zones(waypoints=wp, shelters=shelters, max_gap_m=max_gap_m)
        else:
            sr = shield_result if isinstance(shield_result, dict) else evaluate_route_shields(
                heading_deg=heading_deg, waypoints=wp, shelters=shelters, origin=origin, max_distance_m=max_distance_m,
            )
            cue = voice_driving_cue(sr)
            res = {
                "ok": True, "mode": str(sr.get("mode") or "offline_cached"),
                "voice_cue_he": cue, "word_count": len(cue.split()),
                "nearest_shelter": sr.get("nearest_shelter"),
                "safety_disclaimer": sr.get("safety_disclaimer") or OREF_V4_DISCLAIMER,
            }
    except (TypeError, ValueError) as exc:
        return _err(400, OREF_V4_INVALID_INPUT, str(exc), action=act, tenant_id=tid)

    return {
        **res, "action": act, "tenant_id": tid, "status_code": 200,
        "read_only": True, "executed_write": False,
        "untrusted_data": _wrap(res), "safety_disclaimer": res.get("safety_disclaimer") or OREF_V4_DISCLAIMER,
    }


__all__ = [
    "MAX_DRILL_HITL_PROPOSALS", "OREF_DRILL_ALLOWED_ACTIONS", "OREF_DRILL_HITL_PROPOSALS",
    "OREF_DRILL_READ_ACTIONS", "OREF_DRILL_WRITE_ACTIONS", "OREF_LIVE_DRILL_ACTION",
    "OREF_LIVE_DRILL_RISK_LEVEL", "OREF_LIVE_DRILL_TTL_SECONDS", "OREF_ROUTE_ALLOWED_ACTIONS",
    "OREF_V5_WRITE_ROLES", "oref_drill_chaos_ops", "oref_route_shield_ops", "reset_oref_v5_state",
]
