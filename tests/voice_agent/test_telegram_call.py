"""Tests for Telegram /call handler and voice_webrtc ops.run.completed dispatch."""

from __future__ import annotations

from typing import Any
from urllib.parse import parse_qs, urlparse

import jwt
import pytest

from services.notification_service.services import dispatcher as notif_dispatcher
from services.notification_service.services.voice_call_handler import handle_voice_call_command
from shared.events import TOPIC_OPS_RUN_COMPLETED
from shared.schemas import DomainEvent

VOICE_SECRET = "telegram-voice-test-secret-key-456"
PWA_URL = "https://voice.example.com"


@pytest.mark.asyncio
async def test_telegram_call_blocks_unauthorized_user(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(notif_dispatcher.settings, "telegram_allowed_user_ids", "1001,2002")
    monkeypatch.setattr(notif_dispatcher.settings, "voice_access_secret", VOICE_SECRET)
    monkeypatch.setattr(notif_dispatcher.settings, "voice_pwa_public_url", PWA_URL)

    sent: list[dict[str, Any]] = []

    async def fake_send(chat_id: str, text: str, **kwargs: Any) -> None:
        sent.append({"chat_id": chat_id, "text": text, "kwargs": kwargs})

    res = await handle_voice_call_command("9999", user_id=9999, send_fn=fake_send)
    assert res["ok"] is False
    assert res["authorized"] is False
    assert "launch_token_issued" not in res
    assert len(sent) == 1
    assert "אין לך הרשאה" in sent[0]["text"]
    assert "reply_markup" not in sent[0]["kwargs"]


@pytest.mark.asyncio
async def test_telegram_call_authorized_user_receives_both_buttons_with_signed_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(notif_dispatcher.settings, "telegram_allowed_user_ids", "1001,2002")
    monkeypatch.setattr(notif_dispatcher.settings, "voice_access_secret", VOICE_SECRET)
    monkeypatch.setattr(notif_dispatcher.settings, "voice_pwa_public_url", PWA_URL)

    sent: list[dict[str, Any]] = []

    async def fake_send(chat_id: str, text: str, **kwargs: Any) -> None:
        sent.append({"chat_id": chat_id, "text": text, "kwargs": kwargs})

    res = await handle_voice_call_command("1001", user_id=1001, send_fn=fake_send)
    assert res["ok"] is True
    assert res["authorized"] is True
    assert res["launch_token_issued"] is True
    assert len(sent) == 1

    markup = sent[0]["kwargs"]["reply_markup"]
    rows = markup["inline_keyboard"]
    assert len(rows) == 2

    webapp_btn = rows[0][0]
    browser_btn = rows[1][0]
    assert webapp_btn["text"] == "🎙️ פתח שיחה בטלגרם"
    assert browser_btn["text"] == "🌐 פתח בדפדפן (לרכב/בלוטות')"

    webapp_url = webapp_btn["web_app"]["url"]
    browser_url = browser_btn["url"]
    assert webapp_url == browser_url
    assert webapp_url.startswith(f"{PWA_URL}/?launch_token=")

    token = parse_qs(urlparse(webapp_url).query)["launch_token"][0]
    claims = jwt.decode(token, VOICE_SECRET, algorithms=["HS256"])
    assert claims["purpose"] == "voice_launch"
    assert claims["sub"] == "1001"
    assert claims["chat_id"] == "1001"
    assert claims["jti"]
    assert 115 <= (claims["exp"] - claims["iat"]) <= 125


@pytest.mark.asyncio
async def test_dispatcher_formats_voice_webrtc_completed_event(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dispatched: list[dict[str, Any]] = []

    async def fake_dispatch(**kwargs: Any) -> None:
        dispatched.append(kwargs)

    monkeypatch.setattr(notif_dispatcher.dispatcher, "dispatch", fake_dispatch)

    event = DomainEvent(
        event_type=TOPIC_OPS_RUN_COMPLETED,
        source_service="mcp-server-service",
        payload={
            "source": "voice_webrtc",
            "task_id": "TASK-9F8E7D",
            "title": "לפרוס תיקון DNS",
            "priority": "high",
            "project": "infra",
        },
    )
    await notif_dispatcher.handle_kafka_event(TOPIC_OPS_RUN_COMPLETED, event)

    assert len(dispatched) == 1
    msg = dispatched[0]
    assert msg["channels"] == ["telegram"]
    assert msg["title"] == "Voice Task Created"
    assert "TASK-9F8E7D" in msg["text"]
    assert "לפרוס תיקון DNS" in msg["text"]
    assert "high" in msg["text"]
    assert "infra" in msg["text"]


@pytest.mark.asyncio
async def test_dispatcher_voice_webrtc_handles_missing_optional_fields(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dispatched: list[dict[str, Any]] = []

    async def fake_dispatch(**kwargs: Any) -> None:
        dispatched.append(kwargs)

    monkeypatch.setattr(notif_dispatcher.dispatcher, "dispatch", fake_dispatch)

    minimal_event = DomainEvent(
        event_type=TOPIC_OPS_RUN_COMPLETED,
        source_service="mcp-server-service",
        payload={"source": "voice_webrtc"},
    )
    await notif_dispatcher.handle_kafka_event(TOPIC_OPS_RUN_COMPLETED, minimal_event)

    assert len(dispatched) == 1
    text = dispatched[0]["text"]
    assert "N/A" in text
    assert "medium" in text
    assert "כללי" in text
