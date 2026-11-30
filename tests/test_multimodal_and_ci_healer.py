"""Isolated dry_run tests for Phase 5.3: Multimodal Telegram, Live Progress, Reply-to-Edit & CI Self-Healer."""

import asyncio
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from services.notification_service import main as notif_main
from services.notification_service.channels import TelegramLiveProgress
from services.notification_service.multimodal import handle_photo_message, handle_voice_message
from services.ops_agent_service.ci_healer import TOPIC_CI_DIAGNOSIS_READY, CISelfHealer
from shared.events import TOPIC_WEBHOOK_GITHUB_RECEIVED, KafkaEventBus
from shared.observability import InMemoryMetricsRegistry


class _MockResponse:
    def __init__(self, json_data: dict[str, Any], status_code: int = 200) -> None:
        self._json, self.status_code, self.text = json_data, status_code, str(json_data)

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise httpx.HTTPStatusError(
                f"HTTP {self.status_code}",
                request=httpx.Request("POST", "http://mock"),
                response=httpx.Response(self.status_code),
            )

    def json(self) -> dict[str, Any]:
        return self._json


@pytest.fixture()
def isolated_notif(monkeypatch: pytest.MonkeyPatch):
    notif_main.dispatcher.clear_history()
    notif_main.event_bus.published_events.clear()
    notif_main.event_bus._local_subscribers.clear()
    for attr, val in (
        ("telegram_bot_token", ""),
        ("telegram_chat_id", "123456"),
        ("telegram_webhook_secret", ""),
        ("slack_webhook_url", ""),
    ):
        monkeypatch.setattr(notif_main.settings, attr, val)
    with TestClient(notif_main.app) as client:
        yield client


def test_voice_to_ops_dry_run_and_dispatch():
    replies: list[tuple[str, str]] = []

    async def fake_reply(chat_id: str, text: str, _kb: dict[str, Any] | None) -> None:
        replies.append((chat_id, text))

    async def fake_transcriber(audio: bytes, file_path: str, meta: dict[str, Any]) -> str:
        assert b"voice_001" in audio
        return "Summarize failed CI jobs from today"

    msg = {"chat": {"id": 123456}, "voice": {"file_id": "voice_001", "duration": 6, "mime_type": "audio/ogg"}}
    res = asyncio.run(
        handle_voice_message(msg, settings=notif_main.settings, send_reply=fake_reply, transcriber=fake_transcriber, dry_run=True)
    )
    assert res["ok"] is True and res["type"] == "voice" and res["mode"] == "dry_run"
    assert res["transcription"] == "Summarize failed CI jobs from today"
    assert "Summarize failed CI jobs" in res["supervisor_output"]
    assert len(replies) == 1 and "Transcription:" in replies[0][1]


def test_screenshot_to_issue_dry_run_enqueues_hitl_with_edit_buttons():
    replies: list[tuple[str, str, dict[str, Any] | None]] = []

    async def fake_reply(chat_id: str, text: str, kb: dict[str, Any] | None) -> None:
        replies.append((chat_id, text, kb))

    msg = {
        "chat": {"id": 123456},
        "caption": "Traceback: AssertionError: /api/v1/ops/run returned HTTP 500",
        "photo": [{"file_id": "small_thumb", "width": 90}, {"file_id": "hd_shot_99", "width": 1280}],
    }
    res = asyncio.run(handle_photo_message(msg, settings=notif_main.settings, send_reply=fake_reply, dry_run=True))
    assert res["ok"] is True and res["type"] == "screenshot_issue" and res["mode"] == "dry_run"
    assert "AssertionError" in res["diagnostics"]["title"] and len(res["related_specs"]) == 1
    callbacks = [b["callback_data"] for b in res["reply_markup"]["inline_keyboard"][0]]
    assert callbacks == [f"approve:{res['action_id']}", f"edit:{res['action_id']}", f"reject:{res['action_id']}"]
    assert len(replies) == 1 and replies[0][2] == res["reply_markup"]


def test_throttled_live_progress_edit_message_text():
    now = [100.0]
    progress = TelegramLiveProgress(chat_id="123456", message_id=42, bot_token="", min_interval_seconds=2.0, clock=lambda: now[0])
    assert asyncio.run(progress.update("Step 1: Starting...")) is True
    now[0] = 100.5
    assert asyncio.run(progress.update("Step 2: Throttled")) is False
    now[0] = 102.5
    assert asyncio.run(progress.update("Step 1: Starting...")) is False
    assert asyncio.run(progress.update("Step 3: Completed")) is True
    now[0] = 102.6
    assert asyncio.run(progress.update("Final summary", force=True)) is True
    assert progress.edit_count == 3 and progress.skipped_count == 2
    assert progress.edits[-1]["mode"] == "dry_run" and progress.edits[-1]["payload"]["message_id"] == 42


def test_reply_to_edit_and_slash_edit_forward_patch_to_hitl(isolated_notif: TestClient, monkeypatch: pytest.MonkeyPatch):
    patched: list[tuple[str, dict[str, Any]]] = []

    class FakeAsyncClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "FakeAsyncClient":
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def patch(self, url: str, json: dict[str, Any]) -> _MockResponse:
            patched.append((url, json))
            return _MockResponse({"action_id": url.rsplit("/", 1)[-1], "status": "pending", **json})

        async def post(self, url: str, json: dict[str, Any]) -> _MockResponse:
            return _MockResponse({"ok": True})

    monkeypatch.setattr(notif_main.httpx, "AsyncClient", FakeAsyncClient)

    r1 = isolated_notif.post(
        "/api/v1/notifications/telegram/callback",
        json={
            "message": {
                "chat": {"id": 123456},
                "text": "Updated PR description with root cause",
                "reply_to_message": {"text": "HITL Approval Requested\n• Action ID: `act_edit1`"},
            }
        },
    )
    assert r1.status_code == 200 and r1.json()["ok"] is True and r1.json()["type"] == "edit"
    assert patched[0][0].endswith("/api/v1/hitl/act_edit1")
    assert patched[0][1]["summary"] == "Updated PR description with root cause"

    r2 = isolated_notif.post(
        "/api/v1/notifications/telegram/callback",
        json={"message": {"chat": {"id": 123456}, "text": '/edit act_edit2 {"summary": "New Title"}'}},
    )
    assert r2.status_code == 200 and patched[1][0].endswith("/api/v1/hitl/act_edit2")
    assert patched[1][1]["summary"] == "New Title"

    r3 = isolated_notif.post(
        "/api/v1/notifications/telegram/callback",
        json={"callback_query": {"id": "cb_e1", "data": "edit:act_edit2", "message": {"chat": {"id": 123456}}}},
    )
    assert r3.status_code == 200 and r3.json()["type"] == "edit_prompt"


def test_ci_healer_end_to_end_to_telegram_notification(isolated_notif: TestClient):
    bus = KafkaEventBus(service_name="ops-agent-service", enabled=False)
    metrics = InMemoryMetricsRegistry()
    healer = CISelfHealer(event_bus=bus, metrics_registry=metrics, dry_run=True)
    healer.subscribe()
    bus.subscribe_local([TOPIC_CI_DIAGNOSIS_READY], notif_main.handle_kafka_event)

    asyncio.run(
        bus.publish(
            topic=TOPIC_WEBHOOK_GITHUB_RECEIVED,
            event_type=TOPIC_WEBHOOK_GITHUB_RECEIVED,
            payload={"github_event": "workflow_run", "repository": "acme/ops", "details": {"conclusion": "success"}},
        )
    )
    assert healer.diagnoses_count == 0

    asyncio.run(
        bus.publish(
            topic=TOPIC_WEBHOOK_GITHUB_RECEIVED,
            event_type=TOPIC_WEBHOOK_GITHUB_RECEIVED,
            payload={
                "github_event": "workflow_run",
                "repository": "acme/ops-crew",
                "details": {"workflow_name": "CI Tests", "run_id": 555, "head_branch": "main", "conclusion": "failure"},
            },
        )
    )
    assert healer.diagnoses_count == 1
    assert "ci_healer_diagnoses_total" in metrics.render_prometheus()
    diag_events = [ev for t, ev in bus.published_events if t == TOPIC_CI_DIAGNOSIS_READY]
    assert len(diag_events) == 1 and "AssertionError" in diag_events[0].payload["root_cause"]

    tg_history = notif_main.dispatcher.get_history(channel="telegram")
    assert len(tg_history) == 1
    rec = tg_history[0]
    assert rec.event_type == TOPIC_CI_DIAGNOSIS_READY
    assert "Root Cause:" in rec.payload["text"] and "Patch Suggestion:" in rec.payload["text"]
    kb = rec.payload["reply_markup"]["inline_keyboard"][0]
    assert [b["callback_data"].split(":")[0] for b in kb] == ["approve", "edit", "reject"]
