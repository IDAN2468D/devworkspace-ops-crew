"""HITL callback token parsing, decision/edit forwarding, and artifact notifications."""

from __future__ import annotations

import logging
from typing import Any

import httpx
from fastapi import HTTPException

from services.notification_service.drive_pdf import upload_approved_action_pdf
from services.notification_service.email_channel import send_telegram_action_email

logger = logging.getLogger(__name__)


def _parse_decision_token(data: str) -> tuple[bool, str]:
    """Parse 'approve:<action_id>' or 'reject:<action_id>' callback tokens."""
    if ":" not in data:
        raise HTTPException(
            status_code=400,
            detail="Invalid callback_data format; expected 'approve:<action_id>' or 'reject:<action_id>'",
        )
    verb, action_id = data.split(":", 1)
    verb_norm = verb.strip().lower()
    action_id_norm = action_id.strip()
    if verb_norm not in ("approve", "reject") or not action_id_norm:
        raise HTTPException(
            status_code=400,
            detail="Invalid callback_data; verb must be 'approve' or 'reject' with a non-empty action_id",
        )
    return verb_norm == "approve", action_id_norm


def _raise_hitl_error(resp: httpx.Response) -> None:
    detail: Any
    try:
        body = resp.json()
        detail = body.get("detail", body)
    except Exception:
        detail = resp.text or f"HITL service returned HTTP {resp.status_code}"
    raise HTTPException(status_code=resp.status_code, detail=detail)


async def _forward_decision_to_hitl(action_id: str, approve: bool, note: str) -> dict[str, Any]:
    from services.notification_service.services.dispatcher import settings

    url = f"{settings.hitl_service_url.rstrip('/')}/api/v1/hitl/{action_id}/decide"
    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            resp = await client.post(url, json={"approve": approve, "note": note})
    except httpx.HTTPError as exc:
        logger.warning("Failed to contact HITL service for action '%s': %s", action_id, exc)
        raise HTTPException(status_code=502, detail=f"Unable to reach HITL service: {exc}") from exc
    if resp.status_code >= 400:
        _raise_hitl_error(resp)
    return resp.json()


async def _forward_edit_to_hitl(action_id: str, patch_payload: dict[str, Any]) -> dict[str, Any]:
    """Forward a Telegram Reply-to-Edit or /edit update to PATCH /api/v1/hitl/{action_id}."""
    from services.notification_service.services.dispatcher import settings

    url = f"{settings.hitl_service_url.rstrip('/')}/api/v1/hitl/{action_id}"
    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            resp = await client.patch(url, json=patch_payload)
    except httpx.HTTPError as exc:
        logger.warning("Failed to patch HITL action '%s': %s", action_id, exc)
        raise HTTPException(status_code=502, detail=f"Unable to reach HITL service: {exc}") from exc
    if resp.status_code >= 400:
        _raise_hitl_error(resp)
    return resp.json()


async def _notify_decision_artifacts(
    *,
    action_id: str,
    approve: bool,
    hitl_response: dict[str, Any],
    source_label: str = "בטלגרם",
) -> dict[str, Any] | None:
    """Upload RTL PDF to Drive (on approve) and email the decision summary."""
    from services.notification_service.services.dispatcher import (
        dispatcher,
        resolve_hook,
        settings,
    )

    pdf_result: dict[str, Any] | None = None
    if approve:
        pdf_result = await upload_approved_action_pdf(
            settings=settings, action_id=action_id, hitl_response=hitl_response
        )
    pdf_url = str((pdf_result or {}).get("url") or "")
    decision_label = "אושרה ובוצעה" if approve else "נדחתה"
    email_body = (
        f"פעולה: {action_id}\nהחלטה: {decision_label}\n"
        f"סוג: {hitl_response.get('action_type', 'action')}\n"
        f"תקציר: {hitl_response.get('summary', '')}\n"
        f"סטטוס: {hitl_response.get('status', '')}"
    )
    if pdf_url:
        email_body += f"\nקישור PDF בדרייב: {pdf_url}"
    send_email = resolve_hook("send_telegram_action_email", send_telegram_action_email)
    await send_email(
        settings=settings,
        dispatcher=dispatcher,
        event_type="telegram.hitl.decided",
        subject=f"DevWorkspace Ops — פעולה {action_id} {decision_label} {source_label}",
        body=email_body,
        action_id=action_id,
    )
    return pdf_result
