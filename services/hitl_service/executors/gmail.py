import base64
from typing import Any

import httpx

from services.hitl_service.config import get_hitl_settings
from services.hitl_service.email_templates import build_styled_email_message
from shared.google_auth import load_google_access_token, refresh_google_access_token

settings = get_hitl_settings()


def load_google_token() -> str | None:
    """Read the saved Google OAuth access_token for live Workspace write execution."""
    return load_google_access_token(settings.google_user_token_path)


def post_google_json(url: str, body: dict[str, Any], access_token: str) -> dict[str, Any]:
    resp = httpx.post(
        url,
        headers={"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"},
        json=body,
        timeout=15.0,
    )
    if resp.status_code == 401:
        refreshed = refresh_google_access_token(settings.google_user_token_path)
        if refreshed:
            resp = httpx.post(
                url,
                headers={"Authorization": f"Bearer {refreshed}", "Content-Type": "application/json"},
                json=body,
                timeout=15.0,
            )
    resp.raise_for_status()
    return resp.json()


def execute_gmail_draft(payload: dict[str, Any]) -> dict[str, Any]:
    to_addr = (payload.get("to") or "").strip()
    subject = payload["subject"]
    body = payload.get("body", "")

    access_token = load_google_token() if settings.use_real_mcp else None
    if settings.use_real_mcp and access_token:
        msg = build_styled_email_message(to_addr=to_addr, subject=subject, body=body)
        raw_message = base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")
        data = post_google_json(
            "https://gmail.googleapis.com/gmail/v1/users/me/drafts",
            {"message": {"raw": raw_message}},
            access_token,
        )
        draft_id = data.get("id")
        return {
            "mode": "live",
            "created_draft": True,
            "draft_id": draft_id,
            "to": to_addr,
            "subject": subject,
            "rollback_payload": {
                "reversible": True,
                "compensating_action": "delete_draft",
                "draft_id": draft_id,
            },
        }

    return {
        "mode": "dry_run",
        "created_draft": True,
        "to": to_addr,
        "subject": subject,
        "rollback_payload": {
            "reversible": True,
            "compensating_action": "delete_draft",
            "draft_id": "dry_run_draft",
        },
    }


def execute_gmail_send(payload: dict[str, Any]) -> dict[str, Any]:
    to_addr = payload["to"]
    subject = payload["subject"]
    body = payload.get("body", "")

    access_token = load_google_token() if settings.use_real_mcp else None
    if settings.use_real_mcp and access_token:
        msg = build_styled_email_message(to_addr=to_addr, subject=subject, body=body)
        raw_message = base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")
        data = post_google_json(
            "https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
            {"raw": raw_message},
            access_token,
        )
        return {
            "mode": "live",
            "sent_email": True,
            "message_id": data.get("id"),
            "to": to_addr,
            "subject": subject,
            "rollback_payload": {
                "reversible": False,
                "compensating_action": None,
                "message_id": data.get("id"),
                "reason": "Sent emails cannot be unsent",
            },
        }

    return {
        "mode": "dry_run",
        "sent_email": True,
        "to": to_addr,
        "subject": subject,
        "rollback_payload": {
            "reversible": False,
            "compensating_action": None,
            "reason": "Sent emails cannot be unsent",
        },
    }
