"""Deterministic isolated tests for Telegram Voice Replies & Simli Mini App Avatar."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from services.api_gateway import main as gateway_main
from services.notification_service import main as notif_main
from services.notification_service.voice_reply import (
    build_simli_avatar_markup,
    send_telegram_voice_reply,
    strip_markdown_for_speech,
)


def test_strip_markdown_for_speech_cleans_formatting_and_urls() -> None:
    raw = "✅ **המשימה הושלמה!** בדוק ב-`https://example.com/pr/12`\n• שורה ראשונה\n• שורה שנייה"
    cleaned = strip_markdown_for_speech(raw)
    assert "**" not in cleaned
    assert "`" not in cleaned
    assert "https://" not in cleaned
    assert "המשימה הושלמה!" in cleaned


@pytest.mark.asyncio
async def test_send_telegram_voice_reply_dry_run_and_disabled() -> None:
    enabled_settings = SimpleNamespace(
        telegram_voice_reply_enabled=True,
        telegram_bot_token="",
        telegram_voice_name="he-IL-HilaNeural",
    )
    res = await send_telegram_voice_reply("12345", "**שלום עידן**, הבדיקה עברה!", enabled_settings)
    assert res["ok"] is True
    assert res["mode"] == "dry_run"
    assert res["voice"] == "he-IL-HilaNeural"
    assert res["bytes"] > 0

    disabled_settings = SimpleNamespace(telegram_voice_reply_enabled=False, telegram_bot_token="")
    skipped = await send_telegram_voice_reply("12345", "שלום", disabled_settings)
    assert skipped["ok"] is False
    assert skipped["skipped"] is True


def test_build_simli_avatar_markup_https_vs_local() -> None:
    text_https, kb_https = build_simli_avatar_markup("https://demo.trycloudflare.com/avatar")
    assert kb_https is not None
    btn = kb_https["inline_keyboard"][0][0]
    assert btn["web_app"]["url"] == "https://demo.trycloudflare.com/avatar"
    assert "Simli" in text_https

    text_local, kb_local = build_simli_avatar_markup("")
    assert kb_local is None
    assert "http://localhost:8000/avatar" in text_local


@pytest.mark.asyncio
async def test_telegram_avatar_and_voice_toggle_commands(monkeypatch: pytest.MonkeyPatch) -> None:
    sent_calls: list[tuple[str, str, dict | None]] = []

    async def fake_send(chat_id: str, text: str, reply_markup: dict | None = None) -> None:
        sent_calls.append((chat_id, text, reply_markup))

    monkeypatch.setattr(notif_main, "_telegram_send_safe", fake_send)
    monkeypatch.setattr(notif_main.settings, "telegram_chat_id", "777")
    monkeypatch.setattr(notif_main.settings, "simli_mini_app_url", "https://ops.example.com/avatar")
    monkeypatch.setattr(notif_main.settings, "telegram_voice_reply_enabled", True)

    avatar_res = await notif_main._process_telegram_message(
        {"chat": {"id": 777}, "from": {"is_bot": False}, "text": "/avatar"}
    )
    assert avatar_res["ok"] is True
    assert avatar_res["has_web_app"] is True
    assert sent_calls[-1][2]["inline_keyboard"][0][0]["web_app"]["url"] == "https://ops.example.com/avatar"

    voice_off = await notif_main._process_telegram_message(
        {"chat": {"id": 777}, "from": {"is_bot": False}, "text": "/voice off"}
    )
    assert voice_off["ok"] is True
    assert voice_off["voice_enabled"] is False
    assert notif_main.settings.telegram_voice_reply_enabled is False


def test_gateway_avatar_mini_app_and_simli_token_demo_and_live(monkeypatch: pytest.MonkeyPatch) -> None:
    client = TestClient(gateway_main.app)

    page = client.get("/avatar")
    assert page.status_code == 200
    assert "telegram-web-app.js" in page.text
    assert "DevWorkspace Ops Crew" in page.text

    monkeypatch.setattr(gateway_main.settings, "simli_api_key", "")
    demo = client.post("/api/v1/avatar/simli/token")
    assert demo.status_code == 200
    assert demo.json()["mode"] == "demo"
    assert demo.json()["configured"] is False

    monkeypatch.setattr(gateway_main.settings, "simli_api_key", "test-simli-key")
    mock_resp = SimpleNamespace(
        raise_for_status=lambda: None,
        json=lambda: {"session_token": "tok_simli_live_123"},
    )
    with patch("services.api_gateway.simli_avatar.httpx.AsyncClient.post", new=AsyncMock(return_value=mock_resp)):
        live = client.post("/api/v1/avatar/simli/token")
    assert live.status_code == 200
    assert live.json()["mode"] == "live"
    assert live.json()["session_token"] == "tok_simli_live_123"
