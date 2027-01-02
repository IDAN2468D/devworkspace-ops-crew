"""Phase 48A MCP Tool #92: oref_defense_policy_ops (policy, diff, calendar conflicts, HITL)."""

from __future__ import annotations

import json
from typing import Any
from uuid import uuid4

from shared.oref_policy_data import (
    DEFAULT_DISTRICT,
    get_district_policy,
    get_mock_meetings,
    get_previous_district_policy,
    normalize_district,
)
from shared.rbac_phase48a_oref import PHASE48A_OREF_WRITE_ROLES
from shared.schemas_phase48a_oref import (
    FORBIDDEN,
    OREF_POLICY_MEETING_SHIFT_ACTION,
    OREF_POLICY_READ_ACTIONS,
    OREF_POLICY_WRITE_ACTIONS,
    OREF_V4_DISCLAIMER,
    OREF_V4_INVALID_INPUT,
    OREF_V4_TENANT_REQUIRED,
    OrefPolicyResult,
    mask_pii_dict,
    mask_pii_text,
    wrap_untrusted_oref_v4a,
)

OREF_POLICY_ALLOWED_ACTIONS: frozenset[str] = OREF_POLICY_READ_ACTIONS | OREF_POLICY_WRITE_ACTIONS
MAX_POLICY_HITL_PROPOSALS = 500
OREF_POLICY_HITL_PROPOSALS: list[dict[str, Any]] = []


def reset_oref_policy_state() -> None:
    """Clear in-memory policy HITL proposals (tests only)."""
    OREF_POLICY_HITL_PROPOSALS.clear()


def _err(status_code: int, code: str, message: str, *, action: str, district: str = "") -> dict[str, Any]:
    safe_msg = mask_pii_text(message)
    return OrefPolicyResult(
        ok=False, action=action, status_code=status_code, error_code=code,
        read_only=action in OREF_POLICY_READ_ACTIONS, executed_write=False,
        district=district, message=safe_msg, untrusted_data=wrap_untrusted_oref_v4a(safe_msg),
        safety_disclaimer=OREF_V4_DISCLAIMER,
    ).model_dump(mode="json")


def _compute_diff(curr: dict[str, Any], prev: dict[str, Any]) -> dict[str, Any]:
    changes: dict[str, dict[str, Any]] = {}
    if curr["activity_level"] != prev["activity_level"]:
        changes["activity_level"] = {"from": prev["activity_level"], "to": curr["activity_level"]}
    for k, v in curr["guidelines"].items():
        if v != prev["guidelines"].get(k):
            changes[f"guidelines.{k}"] = {"from": prev["guidelines"].get(k), "to": v}
    return {
        "previous_activity_level": prev["activity_level"], "current_activity_level": curr["activity_level"],
        "previous_updated_at": prev["updated_at"], "current_updated_at": curr["updated_at"],
        "changed": bool(changes), "changes": changes,
    }


def _find_conflicts(district: str, policy: dict[str, Any]) -> list[dict[str, Any]]:
    limit, level, out = int(policy["guidelines"]["gathering_limit"]), str(policy["activity_level"]), []
    for mtg in get_mock_meetings(district):
        attendees = int(mtg.get("attendees") or 0)
        if str(mtg.get("mode") or "") == "in_person" and (attendees > limit or level == "essential"):
            out.append({
                **mask_pii_dict(mtg), "gathering_limit": limit, "activity_level": level,
                "conflict_reason": f"פגישה פיזית של {attendees} משתתפים חורגת ממגבלת {limit} באזור {district}.",
            })
    return out


def oref_defense_policy_ops(
    action: str = "get_policy",
    district: str = DEFAULT_DISTRICT,
    meeting_id: str = "",
    tenant_id: str = "default",
    caller_role: str = "viewer",
    reason: str = "",
) -> dict[str, Any]:
    """MCP Tool #92: Defense policy guidelines, diff, calendar conflicts, and HITL shift proposal."""
    act, role, tid = (action or "").strip().lower(), (caller_role or "viewer").strip().lower(), (tenant_id or "").strip()
    if act not in OREF_POLICY_ALLOWED_ACTIONS:
        return _err(400, OREF_V4_INVALID_INPUT, f"Unsupported action '{act}'.", action=act)
    if not tid:
        return _err(400, OREF_V4_TENANT_REQUIRED, "tenant_id is required.", action=act)

    norm_dist = normalize_district(mask_pii_text(district))
    curr = get_district_policy(norm_dist)
    level, guidelines, mode = curr["activity_level"], mask_pii_dict(curr["guidelines"]), str(curr.get("source") or "offline_fallback")

    if act == "get_policy":
        return OrefPolicyResult(
            ok=True, action=act, read_only=True, executed_write=False, mode=mode,
            district=norm_dist, activity_level=level, guidelines=guidelines,
            untrusted_data=wrap_untrusted_oref_v4a(json.dumps(curr, ensure_ascii=False)), safety_disclaimer=OREF_V4_DISCLAIMER,
        ).model_dump(mode="json")

    if act == "diff_policy":
        diff = _compute_diff(curr, get_previous_district_policy(norm_dist))
        return OrefPolicyResult(
            ok=True, action=act, read_only=True, executed_write=False, mode=mode,
            district=norm_dist, activity_level=level, guidelines=guidelines, diff=diff,
            untrusted_data=wrap_untrusted_oref_v4a(json.dumps(diff, ensure_ascii=False)), safety_disclaimer=OREF_V4_DISCLAIMER,
        ).model_dump(mode="json")

    conflicts = _find_conflicts(norm_dist, curr)
    if act == "check_calendar_conflicts":
        return OrefPolicyResult(
            ok=True, action=act, read_only=True, executed_write=False, mode=mode,
            district=norm_dist, activity_level=level, guidelines=guidelines, conflicts=conflicts,
            untrusted_data=wrap_untrusted_oref_v4a(json.dumps(conflicts, ensure_ascii=False)), safety_disclaimer=OREF_V4_DISCLAIMER,
        ).model_dump(mode="json")

    if role not in PHASE48A_OREF_WRITE_ROLES:
        return _err(403, FORBIDDEN, "propose_meeting_shift requires operator, developer, or admin role.", action=act, district=norm_dist)

    mid = (meeting_id or "").strip() or (conflicts[0]["meeting_id"] if conflicts else "mtg_unknown")
    matched = next((m for m in get_mock_meetings() if m["meeting_id"] == mid), None)
    title = mask_pii_text(matched["title"]) if matched else mid
    attendees, limit = (int(matched["attendees"]) if matched else 0), int(curr["guidelines"]["gathering_limit"])
    draft_he = (
        f"שלום, בעקבות הנחיות פיקוד העורף באזור {norm_dist} (מדרג {level}, מגבלת התקהלות {limit}), "
        f"מוצע להעביר את הפגישה '{title}' ({mid}, {attendees} משתתפים) למתכונת מקוונת."
    )
    preview = {
        "proposal_id": f"orefpol_{uuid4().hex[:10]}", "tenant_id": tid, "district": norm_dist, "meeting_id": mid,
        "activity_level": level, "gathering_limit": limit, "attendees": attendees, "proposed_mode": "online",
        "reason": mask_pii_text(reason)[:512], "ttl_seconds": 900, "draft_message_he": draft_he,
        "summary": f"העברת פגישה {mid} באזור {norm_dist} למקוון (ממתין לאישור HITL)",
    }
    res = OrefPolicyResult(
        ok=True, action=act, status_code=200, read_only=False, executed_write=False, mode=mode,
        district=norm_dist, activity_level=level, guidelines=guidelines, conflicts=conflicts,
        risk_level="MEDIUM", hitl_action_type=OREF_POLICY_MEETING_SHIFT_ACTION, allow_auto_approve=False,
        dry_run_preview=preview, message="pending_hitl",
        untrusted_data=wrap_untrusted_oref_v4a(json.dumps(preview, ensure_ascii=False)), safety_disclaimer=OREF_V4_DISCLAIMER,
    ).model_dump(mode="json")
    OREF_POLICY_HITL_PROPOSALS.append(res)
    if len(OREF_POLICY_HITL_PROPOSALS) > MAX_POLICY_HITL_PROPOSALS:
        del OREF_POLICY_HITL_PROPOSALS[:-MAX_POLICY_HITL_PROPOSALS]
    return res


__all__ = ["MAX_POLICY_HITL_PROPOSALS", "OREF_POLICY_ALLOWED_ACTIONS", "OREF_POLICY_HITL_PROPOSALS", "oref_defense_policy_ops", "reset_oref_policy_state"]
