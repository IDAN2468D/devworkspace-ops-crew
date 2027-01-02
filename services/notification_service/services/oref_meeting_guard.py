"""HITL-gated meeting pause proposal builder during critical Pikud HaOref alerts (Phase 47)."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from shared.schemas_phase45_oref import SAFETY_DISCLAIMER, wrap_untrusted_oref
from shared.schemas_phase47_oref import (
    OREF_NOTIFY_MEETING_PAUSE_ACTION,
    MeetingPauseProposalRequest,
)


def build_meeting_pause_proposal(
    req: MeetingPauseProposalRequest,
    *,
    tenant_id: str = "default",
) -> dict[str, Any]:
    """Return a HITL v2 proposal (MEDIUM, allow_auto_approve=False) without sending external messages."""
    cat = (req.threat_category or "unknown").strip().lower()
    if req.is_pre_alert or req.is_all_clear or cat in ("pre_alert", "pre_alert_update", "all_clear"):
        return {
            "ok": True,
            "skipped": True,
            "reason": "non_critical_alert",
            "executed_write": False,
            "safety_disclaimer": SAFETY_DISCLAIMER,
        }
    cities_txt = ", ".join(req.cities[:4]) or "אזורי"
    draft_he = (
        f"עדכון אוטומטי: בעקבות התראת פיקוד העורף ({cities_txt}), אני נכנס למרחב המוגן "
        f"ואשוב לפגישה \"{req.meeting_title}\" בעוד כ-10 דקות."
    )
    proposal_id = f"orefmtg_{uuid4().hex[:10]}"
    preview = {
        "proposal_id": proposal_id,
        "tenant_id": tenant_id,
        "meeting_title": req.meeting_title,
        "attendees_count": req.attendees_count,
        "threat_category": cat,
        "cities": list(req.cities)[:12],
        "draft_message_he": draft_he,
        "opt_in_auto_notify": bool(req.opt_in_auto_notify),
    }
    return {
        "ok": True,
        "skipped": False,
        "executed_write": False,
        "hitl_action_type": OREF_NOTIFY_MEETING_PAUSE_ACTION,
        "risk_level": "MEDIUM",
        "allow_auto_approve": False,
        "message": "pending_hitl",
        "proposal_id": proposal_id,
        "draft_message_he": draft_he,
        "dry_run_preview": preview,
        "untrusted_data": wrap_untrusted_oref(draft_he),
        "safety_disclaimer": SAFETY_DISCLAIMER,
    }


__all__ = ["build_meeting_pause_proposal"]
