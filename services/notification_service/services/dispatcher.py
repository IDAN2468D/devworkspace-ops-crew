"""Event dispatch, HITL decision forwarding, and shared runtime state for notification_service."""

from __future__ import annotations

import logging
import sys
from typing import Any

import httpx
from fastapi import HTTPException

from services.notification_service.channels import NotificationDispatcher
from services.notification_service.config import get_notification_settings
from services.notification_service.drive_pdf import upload_approved_action_pdf
from services.notification_service.email_channel import send_telegram_action_email
from services.notification_service.telegram_ui import format_hitl_card, format_scheduler_card
from shared.events import (
    TOPIC_HITL_ACTION_REQUESTED,
    TOPIC_OPS_RUN_COMPLETED,
    TOPIC_SCHEDULER_JOB_EXECUTED,
    KafkaEventBus,
)
from shared.schemas import DomainEvent

logger = logging.getLogger(__name__)

TOPIC_CI_DIAGNOSIS_READY = "ci.diagnosis.ready"

SUBSCRIBED_TOPICS = [
    TOPIC_HITL_ACTION_REQUESTED,
    TOPIC_OPS_RUN_COMPLETED,
    TOPIC_SCHEDULER_JOB_EXECUTED,
    TOPIC_CI_DIAGNOSIS_READY,
]

settings = get_notification_settings()
dispatcher = NotificationDispatcher(settings=settings)
event_bus = KafkaEventBus(
    service_name=settings.service_name,
    bootstrap_servers=settings.kafka_bootstrap_servers,
    enabled=settings.kafka_enabled,
)
_notified_hitl_action_ids: set[str] = set()


def resolve_hook(name: str, default: Any) -> Any:
    """Resolve a potentially monkeypatched symbol from notification_service.main."""
    main_mod = sys.modules.get("services.notification_service.main")
    return getattr(main_mod, name, default) if main_mod is not None else default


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


async def _forward_decision_to_hitl(
    action_id: str,
    approve: bool,
    note: str,
) -> dict[str, Any]:
    url = f"{settings.hitl_service_url.rstrip('/')}/api/v1/hitl/{action_id}/decide"
    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            resp = await client.post(url, json={"approve": approve, "note": note})
    except httpx.HTTPError as exc:
        logger.warning("Failed to contact HITL service for action '%s': %s", action_id, exc)
        raise HTTPException(
            status_code=502,
            detail=f"Unable to reach HITL service: {exc}",
        ) from exc

    if resp.status_code >= 400:
        detail: Any
        try:
            body = resp.json()
            detail = body.get("detail", body)
        except Exception:
            detail = resp.text or f"HITL service returned HTTP {resp.status_code}"
        raise HTTPException(status_code=resp.status_code, detail=detail)

    return resp.json()


async def _forward_edit_to_hitl(
    action_id: str,
    patch_payload: dict[str, Any],
) -> dict[str, Any]:
    """Forward a Telegram Reply-to-Edit or /edit update to PATCH /api/v1/hitl/{action_id}."""
    url = f"{settings.hitl_service_url.rstrip('/')}/api/v1/hitl/{action_id}"
    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            resp = await client.patch(url, json=patch_payload)
    except httpx.HTTPError as exc:
        logger.warning("Failed to patch HITL action '%s': %s", action_id, exc)
        raise HTTPException(
            status_code=502,
            detail=f"Unable to reach HITL service: {exc}",
        ) from exc

    if resp.status_code >= 400:
        detail: Any
        try:
            body = resp.json()
            detail = body.get("detail", body)
        except Exception:
            detail = resp.text or f"HITL service returned HTTP {resp.status_code}"
        raise HTTPException(status_code=resp.status_code, detail=detail)

    return resp.json()


async def _notify_decision_artifacts(
    *,
    action_id: str,
    approve: bool,
    hitl_response: dict[str, Any],
    source_label: str = "בטלגרם",
) -> dict[str, Any] | None:
    """Upload RTL PDF to Drive (on approve) and email the decision summary."""
    pdf_result: dict[str, Any] | None = None
    if approve:
        pdf_result = await upload_approved_action_pdf(
            settings=settings,
            action_id=action_id,
            hitl_response=hitl_response,
        )
    pdf_url = str((pdf_result or {}).get("url") or "")
    decision_label = "אושרה ובוצעה" if approve else "נדחתה"
    email_body = (
        f"פעולה: {action_id}\n"
        f"החלטה: {decision_label}\n"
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


async def handle_kafka_event(topic: str, event: DomainEvent) -> None:
    """Format Kafka domain events into mobile alerts and dispatch via Telegram/Slack."""
    payload = event.payload

    if topic == TOPIC_HITL_ACTION_REQUESTED or event.event_type == TOPIC_HITL_ACTION_REQUESTED:
        action_id = str(payload.get("action_id") or event.event_id[:8])
        if action_id in _notified_hitl_action_ids:
            return
        _notified_hitl_action_ids.add(action_id)
        agent_name = str(payload.get("agent_name") or "UnknownAgent")
        action_type = str(payload.get("action_type") or "action")
        summary = str(payload.get("summary") or "Pending approval required")
        inner_payload = payload.get("payload") if isinstance(payload.get("payload"), dict) else {}
        dry_run_preview = payload.get("dry_run_preview") or inner_payload.get("dry_run_preview")
        text = format_hitl_card(action_id, agent_name, action_type, summary, dry_run_preview=dry_run_preview)
        await dispatcher.dispatch(
            text=text,
            event_type=event.event_type,
            action_id=action_id,
            title="HITL Approval Requested",
            dry_run_preview=dry_run_preview,
        )
        return

    if topic == TOPIC_OPS_RUN_COMPLETED or event.event_type == TOPIC_OPS_RUN_COMPLETED:
        if payload.get("source") == "telegram":
            return
        summary = str(payload.get("summary") or "Ops run finished")
        pending_count = payload.get("pending_actions_count", 0)
        text = (
            "🤖 **הרצת צוות הסוכנים הושלמה**\n"
            "───────────────\n"
            f"🛡️ **ממתינות לאישור:** `{pending_count}`\n\n"
            f"> {summary[:280]}"
        )
        await dispatcher.dispatch(text=text, event_type=event.event_type, title="Ops Crew Run Completed")
        return

    if topic == TOPIC_SCHEDULER_JOB_EXECUTED or event.event_type == TOPIC_SCHEDULER_JOB_EXECUTED:
        job_id = str(payload.get("job_id") or "unknown")
        name = str(payload.get("name") or job_id)
        status = str(payload.get("status") or "unknown")
        job_type = str(payload.get("job_type") or "job")
        result_obj = payload.get("result")
        out_snippet = str(result_obj.get("supervisor_output") or "") if isinstance(result_obj, dict) else ""
        text = format_scheduler_card(name, job_id, job_type, status, out_snippet)
        await dispatcher.dispatch(text=text, event_type=event.event_type, title="Scheduled Job Executed")
        return

    if topic == TOPIC_CI_DIAGNOSIS_READY or event.event_type == TOPIC_CI_DIAGNOSIS_READY:
        action_id = str(payload.get("action_id") or f"ci_{event.event_id[:8]}")
        repo = str(payload.get("repository") or "unknown/repo")
        workflow = str(payload.get("workflow_name") or "CI")
        run_id = payload.get("run_id") or "n/a"
        root_cause = str(payload.get("root_cause") or "Root cause analysis unavailable")
        patch = str(payload.get("patch_suggestion") or payload.get("fix_proposal") or "No patch suggested")
        text = (
            f"*CI Self-Healing Diagnosis Ready*\n"
            f"• Action ID: `{action_id}`\n"
            f"• Repo: `{repo}` | Workflow: `{workflow}` (run `{run_id}`)\n"
            f"• Root Cause: {root_cause[:400]}\n"
            f"• Patch Suggestion:\n```\n{patch[:800]}\n```"
        )
        debounce_key = str(payload.get("debounce_key") or "").strip() or None
        await dispatcher.dispatch(
            text=text,
            event_type=TOPIC_CI_DIAGNOSIS_READY,
            action_id=action_id,
            title="CI Self-Healing Diagnosis Ready",
            channels=["telegram"],
            include_edit=True,
            debounce_key=debounce_key,
        )
        return

    logger.debug("Ignoring unhandled topic=%s event_type=%s", topic, event.event_type)
