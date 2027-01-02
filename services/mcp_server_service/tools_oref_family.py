"""Phase 48B MCP Tool #95: oref_family_comm_ops (escalation status, fallback, HITL v2)."""

from __future__ import annotations

import json
from typing import Any
from uuid import uuid4

from shared.rbac_phase48b_oref import PHASE48B_OREF_WRITE_ROLES
from shared.schemas_phase48b_oref import (
    FORBIDDEN,
    OREF_FAMILY_BROADCAST_ACTION,
    OREF_FAMILY_ESCALATE_ACTION,
    OREF_FAMILY_READ_ACTIONS,
    OREF_FAMILY_WRITE_ACTIONS,
    OREF_V4_DISCLAIMER,
    OREF_V4_INVALID_INPUT,
    OREF_V4_TENANT_REQUIRED,
    OREF_V4B_DEFAULT_ESCALATION_MINUTES,
    OREF_V4B_RECOMMENDED_FALLBACK,
    OrefFamilyCommResult,
    mask_identifier_tail,
    mask_pii_text,
    wrap_untrusted_oref_v4a,
)

OREF_FAMILY_ALLOWED_ACTIONS: frozenset[str] = OREF_FAMILY_READ_ACTIONS | OREF_FAMILY_WRITE_ACTIONS
MAX_FAMILY_HITL_PROPOSALS = 500
OREF_FAMILY_HITL_PROPOSALS: list[dict[str, Any]] = []
_SAMPLE_CHECKIN_MEMBERS: tuple[dict[str, Any], ...] = (
    {"member_id": "97250111234", "channel": "telegram_dm", "status": "pending", "elapsed_minutes": 14.0},
    {"member_id": "97252995678", "channel": "telegram_dm", "status": "safe", "elapsed_minutes": 2.0},
)


def reset_oref_family_state() -> None:
    """Clear in-memory family HITL proposals (tests only)."""
    OREF_FAMILY_HITL_PROPOSALS.clear()


def _err(status_code: int, code: str, message: str, *, action: str, tenant_id: str = "", session_id: str = "") -> dict[str, Any]:
    safe_msg = mask_pii_text(message)
    return OrefFamilyCommResult(
        ok=False, action=action, tenant_id=tenant_id, session_id=session_id,
        status_code=status_code, error_code=code, read_only=action in OREF_FAMILY_READ_ACTIONS,
        executed_write=False, message=safe_msg, untrusted_data=wrap_untrusted_oref_v4a(safe_msg),
        safety_disclaimer=OREF_V4_DISCLAIMER,
    ).model_dump(mode="json")


def _mask_pending_members(raw_members: list[dict[str, Any]], threshold_minutes: int) -> tuple[list[dict[str, Any]], bool]:
    pending: list[dict[str, Any]] = []
    due = False
    for m in raw_members:
        status = str(m.get("status") or "pending").strip().lower()
        if status in ("safe", "in_shelter"):
            continue
        elapsed = max(0.0, float(m.get("elapsed_minutes") or 0.0))
        ident = m.get("member_id") or m.get("chat_id") or m.get("phone") or m.get("member_masked") or ""
        if elapsed >= threshold_minutes:
            due = True
        pending.append({
            "member_masked": mask_identifier_tail(ident),
            "channel": str(m.get("channel") or "telegram_dm"),
            "status": status,
            "elapsed_minutes": elapsed,
        })
    return pending, due


def oref_family_comm_ops(
    action: str = "escalation_status",
    session_id: str = "",
    tenant_id: str = "default",
    escalation_minutes: int = OREF_V4B_DEFAULT_ESCALATION_MINUTES,
    message_text: str = "",
    caller_role: str = "viewer",
    *,
    members: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """MCP Tool #95: Family check-in escalation status, fallback plan, and HITL v2 proposals."""
    act = (action or "").strip().lower()
    role = (caller_role or "viewer").strip().lower()
    tid = (tenant_id or "").strip()
    sid = mask_pii_text(session_id)[:64]
    if act not in OREF_FAMILY_ALLOWED_ACTIONS:
        return _err(400, OREF_V4_INVALID_INPUT, f"Unsupported action '{act}'.", action=act, tenant_id=tid, session_id=sid)
    if not tid:
        return _err(400, OREF_V4_TENANT_REQUIRED, "tenant_id is required.", action=act, session_id=sid)

    try:
        threshold = max(1, min(int(escalation_minutes), 240))
    except (TypeError, ValueError):
        return _err(400, OREF_V4_INVALID_INPUT, "Invalid escalation_minutes value.", action=act, tenant_id=tid, session_id=sid)

    raw_members = list(members) if members is not None else [dict(m) for m in _SAMPLE_CHECKIN_MEMBERS]
    pending, due = _mask_pending_members(raw_members, threshold)
    fallback = list(OREF_V4B_RECOMMENDED_FALLBACK)

    if act == "escalation_status":
        payload = {"session_id": sid, "escalation_minutes": threshold, "escalation_due": due, "pending_members": pending, "recommended_fallback": fallback}
        return OrefFamilyCommResult(
            ok=True, action=act, tenant_id=tid, session_id=sid, read_only=True, executed_write=False,
            escalation_due=due, pending_members=pending, recommended_fallback=fallback,
            untrusted_data=wrap_untrusted_oref_v4a(json.dumps(payload, ensure_ascii=False)),
            safety_disclaimer=OREF_V4_DISCLAIMER,
        ).model_dump(mode="json")

    if act == "fallback_plan":
        payload = {"session_id": sid, "escalation_minutes": threshold, "recommended_fallback": fallback, "pending_count": len(pending)}
        return OrefFamilyCommResult(
            ok=True, action=act, tenant_id=tid, session_id=sid, read_only=True, executed_write=False,
            escalation_due=due, pending_members=pending, recommended_fallback=fallback,
            message=f"סדר ערוצי גיבוי לאחר {threshold} דקות: " + " -> ".join(fallback),
            untrusted_data=wrap_untrusted_oref_v4a(json.dumps(payload, ensure_ascii=False)),
            safety_disclaimer=OREF_V4_DISCLAIMER,
        ).model_dump(mode="json")

    if role not in PHASE48B_OREF_WRITE_ROLES:
        return _err(403, FORBIDDEN, f"{act} requires operator, developer, or admin role.", action=act, tenant_id=tid, session_id=sid)

    safe_msg = mask_pii_text(message_text)[:512]
    if act == "propose_calm_broadcast":
        hitl_action, prop_id = OREF_FAMILY_BROADCAST_ACTION, f"oreffam_{uuid4().hex[:10]}"
        draft_he = safe_msg or "עדכון הרגעה: כולם בטוחים וממשיכים לפעול לפי הנחיות פיקוד העורף."
        summary = f"שידור הודעת הרגעה למשפחה (סשן {sid or 'כללי'}) — ממתין לאישור HITL"
    else:
        hitl_action, prop_id = OREF_FAMILY_ESCALATE_ACTION, f"orefesc_{uuid4().hex[:10]}"
        draft_he = safe_msg or f"תזכורת דחופה: {len(pending)} משתתפים טרם אישרו קשר מעל {threshold} דקות."
        summary = f"הסלמת קשר למשפחה דרך ערוצי גיבוי ({len(pending)} ממתינים) — ממתין לאישור HITL"

    preview = {
        "proposal_id": prop_id, "tenant_id": tid, "session_id": sid,
        "escalation_minutes": threshold, "pending_members": pending,
        "recommended_fallback": fallback, "draft_message_he": draft_he,
        "ttl_seconds": 600, "summary": summary,
    }
    res = OrefFamilyCommResult(
        ok=True, action=act, tenant_id=tid, session_id=sid, status_code=200,
        read_only=False, executed_write=False, escalation_due=due,
        pending_members=pending, recommended_fallback=fallback,
        risk_level="MEDIUM", ttl_seconds=600, hitl_action_type=hitl_action,
        allow_auto_approve=False, dry_run_preview=preview, message="pending_hitl",
        untrusted_data=wrap_untrusted_oref_v4a(json.dumps(preview, ensure_ascii=False)),
        safety_disclaimer=OREF_V4_DISCLAIMER,
    ).model_dump(mode="json")
    OREF_FAMILY_HITL_PROPOSALS.append(res)
    if len(OREF_FAMILY_HITL_PROPOSALS) > MAX_FAMILY_HITL_PROPOSALS:
        del OREF_FAMILY_HITL_PROPOSALS[:-MAX_FAMILY_HITL_PROPOSALS]
    return res


__all__ = [
    "MAX_FAMILY_HITL_PROPOSALS", "OREF_FAMILY_ALLOWED_ACTIONS",
    "OREF_FAMILY_HITL_PROPOSALS", "oref_family_comm_ops", "reset_oref_family_state",
]
