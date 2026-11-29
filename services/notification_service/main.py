import asyncio
import hmac
import logging
from contextlib import asynccontextmanager
from typing import Any

import httpx
from fastapi import FastAPI, Header, HTTPException, Query
from pydantic import BaseModel, Field

from services.notification_service.channels import NotificationDispatcher, NotificationRecord
from services.notification_service.config import get_notification_settings
from shared.errors import register_error_handlers
from shared.events import (
    TOPIC_HITL_ACTION_REQUESTED,
    TOPIC_OPS_RUN_COMPLETED,
    TOPIC_SCHEDULER_JOB_EXECUTED,
    KafkaEventBus,
)
from shared.observability import register_observability
from shared.schemas import DomainEvent

logger = logging.getLogger(__name__)

SUBSCRIBED_TOPICS = [
    TOPIC_HITL_ACTION_REQUESTED,
    TOPIC_OPS_RUN_COMPLETED,
    TOPIC_SCHEDULER_JOB_EXECUTED,
]

settings = get_notification_settings()
dispatcher = NotificationDispatcher(settings=settings)
event_bus = KafkaEventBus(
    service_name=settings.service_name,
    bootstrap_servers=settings.kafka_bootstrap_servers,
    enabled=settings.kafka_enabled,
)


class TestNotificationRequest(BaseModel):
    message: str = Field(..., min_length=1)
    title: str | None = "Test Notification"
    action_id: str | None = None
    channels: list[str] | None = None


class SlackInteractiveRequest(BaseModel):
    action_id: str | None = None
    approve: bool | None = None
    decision: str | None = None
    note: str | None = None
    actions: list[dict[str, Any]] | None = None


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
        async with httpx.AsyncClient(timeout=10.0) as client:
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


async def handle_kafka_event(topic: str, event: DomainEvent) -> None:
    """Format Kafka domain events into mobile alerts and dispatch via Telegram/Slack."""
    payload = event.payload

    if topic == TOPIC_HITL_ACTION_REQUESTED or event.event_type == TOPIC_HITL_ACTION_REQUESTED:
        action_id = str(payload.get("action_id") or event.event_id[:8])
        agent_name = str(payload.get("agent_name") or "UnknownAgent")
        action_type = str(payload.get("action_type") or "action")
        summary = str(payload.get("summary") or "Pending approval required")
        text = (
            f"*HITL Approval Requested*\n"
            f"• Action ID: `{action_id}`\n"
            f"• Agent: `{agent_name}`\n"
            f"• Type: `{action_type}`\n"
            f"• Summary: {summary}"
        )
        await dispatcher.dispatch(
            text=text,
            event_type=event.event_type,
            action_id=action_id,
            title="HITL Approval Requested",
        )
        return

    if topic == TOPIC_OPS_RUN_COMPLETED or event.event_type == TOPIC_OPS_RUN_COMPLETED:
        summary = str(payload.get("summary") or "Ops run finished")
        pending_count = payload.get("pending_actions_count", 0)
        text = (
            f"*Ops Crew Run Completed*\n"
            f"• Pending HITL actions: `{pending_count}`\n"
            f"• Summary: {summary[:280]}"
        )
        await dispatcher.dispatch(
            text=text,
            event_type=event.event_type,
            title="Ops Crew Run Completed",
        )
        return

    if topic == TOPIC_SCHEDULER_JOB_EXECUTED or event.event_type == TOPIC_SCHEDULER_JOB_EXECUTED:
        job_id = str(payload.get("job_id") or "unknown")
        name = str(payload.get("name") or job_id)
        status = str(payload.get("status") or "unknown")
        job_type = str(payload.get("job_type") or "job")
        text = (
            f"*Scheduled Job Executed*\n"
            f"• Job: `{name}` (`{job_id}`)\n"
            f"• Type: `{job_type}`\n"
            f"• Status: `{status}`"
        )
        await dispatcher.dispatch(
            text=text,
            event_type=event.event_type,
            title="Scheduled Job Executed",
        )
        return

    logger.debug("Ignoring unhandled topic=%s event_type=%s", topic, event.event_type)


_telegram_poll_task: asyncio.Task[None] | None = None


async def _telegram_api_post(method: str, payload: dict[str, Any]) -> None:
    """Best-effort call to Telegram Bot API (answerCallbackQuery / sendMessage)."""
    if not settings.telegram_bot_token:
        return
    url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/{method}"
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(url, json=payload)
            resp.raise_for_status()
    except Exception as exc:
        logger.warning("Telegram API '%s' call failed: %s", method, exc)


async def _process_telegram_callback_query(callback_query: dict[str, Any]) -> dict[str, Any]:
    """Process a Telegram inline-button callback_query, decide in HITL, and confirm in chat."""
    callback_query_id = str(callback_query.get("id") or "")
    raw_data = str(callback_query.get("data") or "")
    chat_id = str(
        (callback_query.get("message") or {}).get("chat", {}).get("id")
        or settings.telegram_chat_id
        or ""
    )

    approve, action_id = _parse_decision_token(raw_data)

    try:
        hitl_response = await _forward_decision_to_hitl(
            action_id=action_id,
            approve=approve,
            note="Decided via Telegram",
        )
        ack_text = (
            f"✅ Action {action_id} approved and executed"
            if approve
            else f"❌ Action {action_id} rejected"
        )
        result: dict[str, Any] = {
            "ok": True,
            "source": "telegram",
            "action_id": action_id,
            "approved": approve,
            "hitl_response": hitl_response,
        }
    except HTTPException as exc:
        ack_text = f"⚠️ Action {action_id}: {exc.detail}"
        result = {
            "ok": False,
            "source": "telegram",
            "action_id": action_id,
            "approved": approve,
            "error": str(exc.detail),
        }

    if callback_query_id:
        await _telegram_api_post(
            "answerCallbackQuery",
            {"callback_query_id": callback_query_id, "text": ack_text[:200]},
        )
    if chat_id:
        await _telegram_api_post(
            "sendMessage",
            {"chat_id": chat_id, "text": ack_text},
        )
    return result


async def _telegram_poll_loop() -> None:
    """Long-poll Telegram getUpdates for callback_query button clicks on localhost."""
    offset: int | None = None
    url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/getUpdates"
    logger.info("Telegram getUpdates long-polling started for %s", settings.service_name)
    try:
        while True:
            req_payload: dict[str, Any] = {
                "timeout": 15,
                "allowed_updates": ["callback_query"],
            }
            if offset is not None:
                req_payload["offset"] = offset
            try:
                async with httpx.AsyncClient(timeout=25.0) as client:
                    resp = await client.post(url, json=req_payload)
                    resp.raise_for_status()
                    data = resp.json()
                for update in data.get("result", []):
                    update_id = update.get("update_id")
                    if update_id is not None:
                        offset = int(update_id) + 1
                    cb = update.get("callback_query")
                    if isinstance(cb, dict):
                        cb_data = str(cb.get("data") or "")
                        if cb_data.startswith(("approve:", "reject:")):
                            await _process_telegram_callback_query(cb)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("Telegram polling error: %s", exc)
                await asyncio.sleep(3)
    except asyncio.CancelledError:
        logger.info("Telegram getUpdates long-polling stopped")


@asynccontextmanager
async def lifespan(_: FastAPI):
    global _telegram_poll_task
    await event_bus.start_consumer(
        topics=SUBSCRIBED_TOPICS,
        group_id=settings.kafka_group_id,
        handler=handle_kafka_event,
    )
    if settings.telegram_polling_enabled and settings.telegram_bot_token:
        _telegram_poll_task = asyncio.create_task(_telegram_poll_loop())
    try:
        yield
    finally:
        if _telegram_poll_task is not None:
            _telegram_poll_task.cancel()
            try:
                await _telegram_poll_task
            except asyncio.CancelledError:
                pass
            _telegram_poll_task = None
        await event_bus.stop()


app = FastAPI(
    title="DevWorkspace Notification Service",
    version="2.0.0",
    description="Kafka alert dispatcher and Telegram/Slack mobile HITL approval callbacks",
    lifespan=lifespan,
)
register_error_handlers(app, settings.service_name)
register_observability(app, settings.service_name)


@app.get("/health")
def health() -> dict[str, Any]:
    return {
        "service": settings.service_name,
        "status": "ok",
        "kafka_enabled": settings.kafka_enabled,
        "telegram_configured": dispatcher.telegram_configured,
        "telegram_polling_active": _telegram_poll_task is not None and not _telegram_poll_task.done(),
        "slack_configured": dispatcher.slack_configured,
        "history_count": len(dispatcher.history),
    }


@app.get("/api/v1/notifications/history")
def list_notification_history(
    limit: int = Query(default=50, ge=1, le=200),
    channel: str | None = None,
) -> dict[str, Any]:
    records: list[NotificationRecord] = dispatcher.get_history(limit=limit, channel=channel)
    return {
        "total": len(records),
        "notifications": [r.model_dump(mode="json") for r in records],
    }


@app.post("/api/v1/notifications/test")
async def send_test_notification(req: TestNotificationRequest) -> dict[str, Any]:
    try:
        records = await dispatcher.dispatch(
            text=req.message,
            event_type="notification.test",
            action_id=req.action_id,
            title=req.title,
            channels=req.channels,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "dispatched": len(records),
        "records": [r.model_dump(mode="json") for r in records],
    }


@app.post("/api/v1/notifications/telegram/callback")
async def telegram_callback(
    update: dict[str, Any],
    x_telegram_bot_api_secret_token: str | None = Header(default=None),
) -> dict[str, Any]:
    if settings.telegram_webhook_secret:
        if not x_telegram_bot_api_secret_token or not hmac.compare_digest(
            x_telegram_bot_api_secret_token,
            settings.telegram_webhook_secret,
        ):
            raise HTTPException(status_code=403, detail="Invalid Telegram webhook secret token")

    callback_query = update.get("callback_query")
    if not isinstance(callback_query, dict):
        raise HTTPException(status_code=400, detail="Missing 'callback_query' object in update")

    raw_data = str(callback_query.get("data") or "")
    approve, action_id = _parse_decision_token(raw_data)

    hitl_response = await _forward_decision_to_hitl(
        action_id=action_id,
        approve=approve,
        note="Decided via Telegram",
    )
    return {
        "ok": True,
        "source": "telegram",
        "action_id": action_id,
        "approved": approve,
        "hitl_response": hitl_response,
    }


@app.post("/api/v1/notifications/slack/interactive")
async def slack_interactive(req: SlackInteractiveRequest) -> dict[str, Any]:
    action_id = req.action_id
    approve = req.approve

    # Also support Slack Block Kit interactive payload format: {"actions": [{"value": "approve:<id>"}]}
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
    hitl_response = await _forward_decision_to_hitl(
        action_id=action_id,
        approve=approve,
        note=note,
    )
    return {
        "ok": True,
        "source": "slack",
        "action_id": action_id,
        "approved": approve,
        "hitl_response": hitl_response,
    }
