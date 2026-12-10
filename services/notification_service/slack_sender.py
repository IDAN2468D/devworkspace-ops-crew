"""Slack Incoming Webhook Block Kit payload builder and sender."""

from __future__ import annotations

import logging
from typing import Any

from services.notification_service.telegram_sender import NotificationRecord
from services.notification_service.telegram_ui import format_dry_run_preview

logger = logging.getLogger(__name__)


def build_slack_payload(
    text: str,
    action_id: str | None = None,
    title: str | None = None,
    dry_run_preview: str | dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Render a Slack Incoming Webhook Block Kit payload with optional HITL preview & action buttons."""
    blocks: list[dict[str, Any]] = []
    if title:
        blocks.append({"type": "header", "text": {"type": "plain_text", "text": title[:150]}})
    blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": text}})

    rendered_preview = format_dry_run_preview(dry_run_preview)
    if rendered_preview:
        blocks.append({
            "type": "section",
            "block_id": f"dry_run_{action_id}" if action_id else "dry_run_preview",
            "text": {"type": "mrkdwn", "text": f"*🔍 Dry-Run Preview*\n{rendered_preview}"},
        })
    if action_id:
        blocks.append({
            "type": "actions",
            "block_id": f"hitl_{action_id}",
            "elements": [
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "Approve"},
                    "style": "primary",
                    "action_id": "hitl_approve",
                    "value": f"approve:{action_id}",
                },
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "Reject"},
                    "style": "danger",
                    "action_id": "hitl_reject",
                    "value": f"reject:{action_id}",
                },
            ],
        })
    return {"text": text, "blocks": blocks}


async def send_slack_message(
    *,
    webhook_url: str,
    text: str,
    event_type: str,
    action_id: str | None = None,
    title: str | None = None,
    dry_run_preview: str | dict[str, Any] | None = None,
) -> NotificationRecord:
    payload = build_slack_payload(
        text=text, action_id=action_id, title=title, dry_run_preview=dry_run_preview
    )
    if not webhook_url:
        return NotificationRecord(
            channel="slack",
            event_type=event_type,
            mode="dry_run",
            delivered=True,
            payload=payload,
            action_id=action_id,
        )

    try:
        from services.notification_service import channels as notif_channels

        async with notif_channels.httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(webhook_url, json=payload)
            resp.raise_for_status()
        return NotificationRecord(
            channel="slack",
            event_type=event_type,
            mode="live",
            delivered=True,
            payload=payload,
            action_id=action_id,
        )
    except Exception as exc:
        logger.warning("Slack notification dispatch failed: %s", exc)
        return NotificationRecord(
            channel="slack",
            event_type=event_type,
            mode="live",
            delivered=False,
            payload=payload,
            action_id=action_id,
            error=str(exc),
        )
