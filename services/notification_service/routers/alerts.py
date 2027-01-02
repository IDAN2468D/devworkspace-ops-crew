"""Health, notification history, and test alert dispatch endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from services.notification_service.channels import NotificationRecord
from services.notification_service.routers.telegram import is_telegram_polling_active
from services.notification_service.services.dispatcher import dispatcher, settings
from services.notification_service.services.oref_map import send_telegram_oref_map
from services.notification_service.voice_reply import send_telegram_voice_reply

router = APIRouter(tags=["Alerts"])


class TestNotificationRequest(BaseModel):
    message: str = Field(..., min_length=1)
    title: str | None = "Test Notification"
    action_id: str | None = None
    channels: list[str] | None = None
    dry_run_preview: str | dict[str, Any] | None = None
    debounce_key: str | None = None
    voice_text: str | None = None
    map_cities: list[str] | None = None
    chat_id: str | None = None


@router.get("/health")
def health() -> dict[str, Any]:
    return {
        "service": settings.service_name,
        "status": "ok",
        "kafka_enabled": settings.kafka_enabled,
        "telegram_configured": dispatcher.telegram_configured,
        "telegram_polling_active": is_telegram_polling_active(),
        "telegram_auto_execute": settings.telegram_auto_execute,
        "telegram_email_notifications_enabled": settings.telegram_email_notifications_enabled,
        "slack_configured": dispatcher.slack_configured,
        "history_count": len(dispatcher.history),
    }


@router.get("/api/v1/notifications/history")
def list_notification_history(
    limit: int = Query(default=50, ge=1, le=200),
    channel: str | None = None,
) -> dict[str, Any]:
    records: list[NotificationRecord] = dispatcher.get_history(limit=limit, channel=channel)
    return {
        "total": len(records),
        "notifications": [r.model_dump(mode="json") for r in records],
    }


@router.post("/api/v1/notifications/test")
async def send_test_notification(req: TestNotificationRequest) -> dict[str, Any]:
    try:
        records = await dispatcher.dispatch(
            text=req.message,
            event_type="notification.test",
            action_id=req.action_id,
            title=req.title,
            channels=req.channels,
            dry_run_preview=req.dry_run_preview,
            debounce_key=req.debounce_key,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    resp: dict[str, Any] = {
        "dispatched": len(records),
        "records": [r.model_dump(mode="json") for r in records],
    }
    if req.voice_text and req.voice_text.strip():
        target_chat = (req.chat_id or settings.telegram_chat_id or "").strip()
        resp["voice"] = await send_telegram_voice_reply(target_chat, req.voice_text.strip(), settings)
    if req.map_cities:
        target_chat = (req.chat_id or settings.telegram_chat_id or "").strip()
        cap = f"🗺️ <b>{req.title or 'מפת התרעה'}</b>\nיישובים: {', '.join(req.map_cities[:12])}"
        resp["map"] = await send_telegram_oref_map(target_chat, settings, alert_cities=req.map_cities, caption=cap)
    return resp
