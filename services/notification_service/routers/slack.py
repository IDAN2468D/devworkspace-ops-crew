"""Slack interactive HITL callback router."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from services.notification_service.services.dispatcher import (
    _forward_decision_to_hitl,
    _notify_decision_artifacts,
    _parse_decision_token,
    resolve_hook,
)

router = APIRouter(tags=["Slack"])


class SlackInteractiveRequest(BaseModel):
    action_id: str | None = None
    approve: bool | None = None
    decision: str | None = None
    note: str | None = None
    actions: list[dict[str, Any]] | None = None


@router.post("/api/v1/notifications/slack/interactive")
async def slack_interactive(req: SlackInteractiveRequest) -> dict[str, Any]:
    action_id = req.action_id
    approve = req.approve

    if (not action_id or approve is None) and req.actions:
        first_value = str(req.actions[0].get("value") or "")
        if first_value:
            approve, action_id = _parse_decision_token(first_value)

    if approve is None and req.decision is not None:
        decision_norm = req.decision.strip().lower()
        if decision_norm in ("approve", "approved", "true", "yes"):
            approve = True
        elif decision_norm in ("reject", "rejected", "false", "no"):
            approve = False
        else:
            raise HTTPException(
                status_code=400,
                detail="Invalid 'decision'; expected 'approve' or 'reject'",
            )

    if not action_id or approve is None:
        raise HTTPException(
            status_code=400,
            detail="Payload must include 'action_id' and 'approve' (or 'decision'), or Slack 'actions'",
        )

    note = req.note or "Decided via Slack"
    forward_decision = resolve_hook("_forward_decision_to_hitl", _forward_decision_to_hitl)
    hitl_response = await forward_decision(
        action_id=action_id,
        approve=approve,
        note=note,
    )
    pdf_result = await _notify_decision_artifacts(
        action_id=action_id,
        approve=approve,
        hitl_response=hitl_response,
        source_label="ב-Slack",
    )
    resp_body: dict[str, Any] = {
        "ok": True,
        "source": "slack",
        "action_id": action_id,
        "approved": approve,
        "hitl_response": hitl_response,
    }
    if pdf_result:
        resp_body["drive_pdf"] = pdf_result
    return resp_body
