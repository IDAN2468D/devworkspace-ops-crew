"""Phase 35E MCP Tool #82: meeting_action_autopilot (HE/EN extract, list, HITL followup bundle)."""

from __future__ import annotations

from typing import Any, Literal

from services.ops_agent_service.meeting_autopilot import (
    analyze_meeting_notes,
    list_meetings,
    propose_followup_bundle,
)
from shared.schemas_phase35_subs import mask_pan
from shared.schemas_phase35_vehicle import mask_israeli_id

SUPPORTED_MEETING_ACTIONS: frozenset[str] = frozenset({
    "summarize",
    "extract_actions",
    "list_meetings",
    "propose_followup_bundle",
})
_VALID_LANGUAGES: frozenset[str] = frozenset({"auto", "he", "en"})


def _err(status_code: int, error_code: str, message: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {
        "ok": False,
        "status_code": status_code,
        "error_code": error_code,
        "supported_actions": sorted(SUPPORTED_MEETING_ACTIONS),
    }
    if message:
        out["error"] = message
    return out


def meeting_action_autopilot(
    action: str = "summarize",
    transcript: str = "",
    title: str = "Untitled Meeting",
    meeting_id: str = "",
    participants: list[str] | None = None,
    recipients: list[str] | None = None,
    action_count: int = 0,
    summary_he: str = "",
    language: str = "auto",
    limit: int = 25,
    tenant_id: str = "default",
) -> dict[str, Any]:
    """Summarize HE/EN meeting notes, extract actions, list meetings, or draft HITL followup."""
    act = (action or "").strip().lower()
    tid = (tenant_id or "default").strip() or "default"
    if act not in SUPPORTED_MEETING_ACTIONS:
        return _err(400, "INVALID_ACTION", f"Unsupported action '{act}'.")

    if act in ("summarize", "extract_actions"):
        if not (transcript or "").strip():
            return _err(400, "EMPTY_TRANSCRIPT", "transcript is required.")
        lang_key = (language or "auto").strip().lower()
        lang: Literal["auto", "he", "en"] = lang_key if lang_key in _VALID_LANGUAGES else "auto"  # type: ignore[assignment]
        rec = analyze_meeting_notes(
            transcript=transcript,
            title=mask_israeli_id(mask_pan(title)),
            meeting_id=meeting_id,
            participants=participants,
            tenant_id=tid,
            language=lang,
        )
        data = rec.model_dump(mode="json")
        if act == "extract_actions":
            return {
                "ok": True,
                "meeting_id": rec.meeting_id,
                "tenant_id": tid,
                "title": rec.title,
                "action_items": data["action_items"],
                "decisions": data["decisions"],
                "risks": data["risks"],
                "injection_detected": rec.injection_detected,
                "untrusted_source": rec.untrusted_source,
                "read_only": True,
                "executed": False,
            }
        return {"ok": True, **data}

    if act == "list_meetings":
        items = list_meetings(tenant_id=tid, limit=max(1, min(int(limit), 100)))
        return {
            "ok": True,
            "tenant_id": tid,
            "read_only": True,
            "count": len(items),
            "meetings": [item.model_dump(mode="json") for item in items],
        }

    mid = (meeting_id or "").strip()
    if not mid:
        return _err(400, "MISSING_MEETING_ID", "meeting_id is required for propose_followup_bundle.")
    draft = propose_followup_bundle(
        meeting_id=mid,
        title=title,
        action_count=max(0, int(action_count)),
        recipients=recipients,
        summary_he=summary_he,
        tenant_id=tid,
    )
    return {
        **draft,
        "ok": True,
        "hitl_required": True,
        "executed": False,
        "allow_auto_approve": False,
        "approval_action": "meeting_followup_bundle",
        "risk_level": "MEDIUM",
        "ttl_seconds": 900,
    }


__all__ = ["SUPPORTED_MEETING_ACTIONS", "meeting_action_autopilot"]
