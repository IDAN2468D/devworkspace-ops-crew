"""MCP Gateway tool #68: calcom_scheduling_bridge (HITL-gated, Phase 28)."""

from __future__ import annotations

from collections import deque
from typing import Any

from services.ops_agent_service.mcp_connectors_phase28 import (
    calcom_draft_booking,
    calcom_get_slots,
)
from shared.rbac import check_tool_rbac

_ALLOWED_ROLES = frozenset({"operator", "developer", "admin"})
CALCOM_EVENTS: deque[dict[str, Any]] = deque(maxlen=200)


def calcom_scheduling_bridge(
    action: str = "slots",
    date_from: str = "",
    date_to: str = "",
    slot_start: str = "",
    event_type_slug: str = "intro-30min",
    attendee_name: str = "",
    attendee_email: str = "",
    attendee_phone: str = "",
    booking_uid: str = "",
    notes: str = "",
    tenant_id: str = "default",
    caller_role: str = "operator",
    role: str | None = None,
    trigger_source: str = "user",
    *,
    event_sink: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Read-Only slot lookup (`slots`) or strictly HITL-gated booking draft (`book`/`reschedule`)."""
    norm_role = (role if role is not None else caller_role or "viewer").strip().lower()
    rbac_role = "developer" if norm_role == "operator" else norm_role
    allowed, reason = check_tool_rbac(
        rbac_role, "calcom_scheduling_bridge", trigger_source=trigger_source
    )
    if not allowed or norm_role not in _ALLOWED_ROLES:
        return {
            "ok": False,
            "status_code": 403,
            "error_code": "FORBIDDEN",
            "detail": reason if not allowed else f"role_forbidden:{norm_role}:calcom_scheduling_bridge",
        }

    act = (action or "slots").strip().lower()
    if act == "slots":
        return calcom_get_slots(
            date_from=date_from,
            date_to=date_to,
            event_type_slug=event_type_slug,
            tenant_id=tenant_id,
        )

    if act in ("book", "reschedule"):
        result = calcom_draft_booking(
            action=act,
            slot_start=slot_start,
            event_type_slug=event_type_slug,
            attendee_name=attendee_name,
            attendee_email=attendee_email,
            attendee_phone=attendee_phone,
            booking_uid=booking_uid,
            notes=notes,
            tenant_id=tenant_id,
        )
        event = result.pop("_event", None)
        if event is not None:
            CALCOM_EVENTS.append(event)
            if event_sink is not None:
                event_sink.append(event)
            result["event_topic"] = event["topic"]
        return result

    return {
        "ok": False,
        "status_code": 400,
        "error_code": "INVALID_ACTION",
        "detail": f"Unsupported action '{act}'. Allowed: slots, book, reschedule.",
    }
