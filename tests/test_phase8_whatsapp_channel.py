"""Phase 8 tests for WhatsApp Cloud API channel, webhook HMAC, HITL buttons, 24h window & gateway."""

from __future__ import annotations

import hashlib
import hmac
import json
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from services.api_gateway import main as gateway_main
from services.notification_service import main as notif_main
from services.notification_service.config import NotificationSettings
from services.notification_service.routers import whatsapp as wa_router
from services.notification_service.services.whatsapp_client import (
    WHATSAPP_WINDOW_TTL_SECONDS,
    WhatsAppCloudClient,
    whatsapp_client,
)


def _sign_meta_body(body: bytes, secret: str) -> str:
    return "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


def _meta_webhook_payload(messages: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "waba_123",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "messages": messages,
                        },
                    }
                ],
            }
        ],
    }


@pytest.fixture(autouse=True)
def _reset_whatsapp_state(monkeypatch: pytest.MonkeyPatch) -> None:
    whatsapp_client.clear_state()
    monkeypatch.setattr(notif_main.settings, "whatsapp_cloud_enabled", False)
    monkeypatch.setattr(notif_main.settings, "whatsapp_verify_token", "verify_secret_123")
    monkeypatch.setattr(notif_main.settings, "whatsapp_app_secret", "meta_app_secret_xyz")
    monkeypatch.setattr(notif_main.settings, "whatsapp_allowed_numbers", "")
    monkeypatch.setattr(notif_main.settings, "whatsapp_default_template_name", "ops_morning_brief")


def test_whatsapp_get_webhook_challenge_valid_and_invalid() -> None:
    client = TestClient(notif_main.app)

    ok_resp = client.get(
        "/api/v1/notifications/whatsapp/webhook",
        params={
            "hub.mode": "subscribe",
            "hub.verify_token": "verify_secret_123",
            "hub.challenge": "challenge_token_999",
        },
    )
    assert ok_resp.status_code == 200
    assert ok_resp.text == "challenge_token_999"

    bad_token = client.get(
        "/api/v1/notifications/whatsapp/webhook",
        params={
            "hub.mode": "subscribe",
            "hub.verify_token": "wrong_token",
            "hub.challenge": "challenge_token_999",
        },
    )
    assert bad_token.status_code == 403

    bad_mode = client.get(
        "/api/v1/notifications/whatsapp/webhook",
        params={
            "hub.mode": "unsubscribe",
            "hub.verify_token": "verify_secret_123",
            "hub.challenge": "challenge_token_999",
        },
    )
    assert bad_mode.status_code == 403


def test_whatsapp_post_hmac_signature_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_ops(sender: str, prompt: str, *, source: str = "whatsapp") -> str:
        return f"ACK:{source}:{sender}"

    monkeypatch.setattr(wa_router, "_forward_to_ops_agent", fake_ops)
    client = TestClient(notif_main.app)
    payload = _meta_webhook_payload(
        [{"from": "972501234567", "id": "wamid.1", "type": "text", "text": {"body": "מה הלוז?"}}]
    )
    raw = json.dumps(payload).encode("utf-8")

    # Missing signature -> 401
    missing_sig = client.post(
        "/api/v1/notifications/whatsapp/webhook",
        content=raw,
        headers={"Content-Type": "application/json"},
    )
    assert missing_sig.status_code == 401

    # Invalid signature -> 401
    bad_sig = client.post(
        "/api/v1/notifications/whatsapp/webhook",
        content=raw,
        headers={"Content-Type": "application/json", "X-Hub-Signature-256": "sha256=deadbeef"},
    )
    assert bad_sig.status_code == 401

    # Valid signature -> 200
    good_sig = client.post(
        "/api/v1/notifications/whatsapp/webhook",
        content=raw,
        headers={
            "Content-Type": "application/json",
            "X-Hub-Signature-256": _sign_meta_body(raw, "meta_app_secret_xyz"),
        },
    )
    assert good_sig.status_code == 200
    body = good_sig.json()
    assert body["ok"] is True
    assert len(body["processed"]) == 1
    assert body["processed"][0]["type"] == "text"
    assert whatsapp_client.is_window_open("972501234567") is True
    assert len(whatsapp_client.sent_messages) == 1
    assert whatsapp_client.sent_messages[0]["type"] == "text"


def test_whatsapp_allowlist_filtering(monkeypatch: pytest.MonkeyPatch) -> None:
    called_senders: list[str] = []

    async def fake_ops(sender: str, prompt: str, *, source: str = "whatsapp") -> str:
        called_senders.append(sender)
        assert '<untrusted_data source="whatsapp">' in prompt
        return "processed"

    monkeypatch.setattr(notif_main.settings, "whatsapp_allowed_numbers", "+972-50-1111111, 972502222222")
    monkeypatch.setattr(wa_router, "_forward_to_ops_agent", fake_ops)

    client = TestClient(notif_main.app)
    payload = _meta_webhook_payload(
        [
            {"from": "972509999999", "id": "wamid.blocked", "type": "text", "text": {"body": "intruder"}},
            {"from": "972501111111", "id": "wamid.ok", "type": "text", "text": {"body": "authorized"}},
        ]
    )
    raw = json.dumps(payload).encode("utf-8")
    resp = client.post(
        "/api/v1/notifications/whatsapp/webhook",
        content=raw,
        headers={
            "Content-Type": "application/json",
            "X-Hub-Signature-256": _sign_meta_body(raw, "meta_app_secret_xyz"),
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert called_senders == ["972501111111"]
    assert len(data["processed"]) == 1
    assert len(data["ignored"]) == 1
    assert data["ignored"][0]["sender"] == "972509999999"
    assert data["ignored"][0]["reason"] == "not_in_allowlist"


def test_whatsapp_interactive_hitl_approve_and_reject(monkeypatch: pytest.MonkeyPatch) -> None:
    decisions: list[dict[str, Any]] = []

    async def fake_hitl_decide(*, action_id: str, approve: bool, note: str) -> dict[str, Any]:
        decisions.append({"action_id": action_id, "approve": approve, "note": note})
        return {"action_id": action_id, "status": "approved" if approve else "rejected"}

    monkeypatch.setattr(notif_main, "_forward_decision_to_hitl", fake_hitl_decide)
    client = TestClient(notif_main.app)
    payload = _meta_webhook_payload(
        [
            {
                "from": "972501234567",
                "type": "interactive",
                "interactive": {
                    "type": "button_reply",
                    "button_reply": {"id": "hitl_approve:act_101", "title": "אשר"},
                },
            },
            {
                "from": "972501234567",
                "type": "interactive",
                "interactive": {
                    "type": "button_reply",
                    "button_reply": {"id": "hitl_reject:act_202", "title": "דחה"},
                },
            },
        ]
    )
    raw = json.dumps(payload).encode("utf-8")
    resp = client.post(
        "/api/v1/notifications/whatsapp/webhook",
        content=raw,
        headers={
            "Content-Type": "application/json",
            "X-Hub-Signature-256": _sign_meta_body(raw, "meta_app_secret_xyz"),
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert len(data["processed"]) == 2
    assert decisions[0]["action_id"] == "act_101"
    assert decisions[0]["approve"] is True
    assert decisions[1]["action_id"] == "act_202"
    assert decisions[1]["approve"] is False
    assert len(whatsapp_client.sent_messages) == 2
    assert "act_101" in whatsapp_client.sent_messages[0]["text"]["body"]
    assert "act_202" in whatsapp_client.sent_messages[1]["text"]["body"]


def test_whatsapp_multimodal_audio_and_image_routing(monkeypatch: pytest.MonkeyPatch) -> None:
    captured_sources: list[str] = []

    async def fake_ops(sender: str, prompt: str, *, source: str = "whatsapp") -> str:
        captured_sources.append(source)
        return f"handled:{source}"

    monkeypatch.setattr(wa_router, "_forward_to_ops_agent", fake_ops)
    client = TestClient(notif_main.app)
    payload = _meta_webhook_payload(
        [
            {
                "from": "972501234567",
                "type": "audio",
                "audio": {"id": "media_aud_1", "transcript_hint": "תן לי תדריך בוקר"},
            },
            {
                "from": "972501234567",
                "type": "image",
                "image": {"id": "media_img_1", "caption": "ValueError: duplicate invoice #42"},
            },
        ]
    )
    raw = json.dumps(payload).encode("utf-8")
    resp = client.post(
        "/api/v1/notifications/whatsapp/webhook",
        content=raw,
        headers={
            "Content-Type": "application/json",
            "X-Hub-Signature-256": _sign_meta_body(raw, "meta_app_secret_xyz"),
        },
    )
    assert resp.status_code == 200
    assert captured_sources == ["whatsapp_audio", "whatsapp_image"]
    processed = resp.json()["processed"]
    assert processed[0]["transcription"] == "תן לי תדריך בוקר"
    assert "ValueError" in processed[1]["diagnostics"]["title"]


@pytest.mark.asyncio
async def test_whatsapp_24h_window_open_vs_closed_template_fallback() -> None:
    now = [1_700_000_000.0]

    class FakeRedis:
        def __init__(self) -> None:
            self.store: dict[str, tuple[str, int]] = {}

        def set(self, key: str, value: str, ex: int = 0) -> None:
            self.store[key] = (value, ex)

        def get(self, key: str) -> str | None:
            item = self.store.get(key)
            return item[0] if item else None

    fake_redis = FakeRedis()
    cfg = NotificationSettings(
        whatsapp_cloud_enabled=False,
        whatsapp_default_template_name="ops_morning_brief",
    )
    wa = WhatsAppCloudClient(settings=cfg, redis_client=fake_redis, clock=lambda: now[0])

    # Before any inbound -> window closed -> template fallback
    res_closed = await wa.send_text("972501234567", "תדריך בוקר")
    assert res_closed["mode"] == "mock"
    assert res_closed["message_type"] == "template"
    assert res_closed["payload"]["template"]["name"] == "ops_morning_brief"

    # Record inbound -> Redis key written with 86400s TTL, window open
    wa.record_inbound("+972 50 123 4567")
    assert "wa:last_inbound:972501234567" in fake_redis.store
    assert fake_redis.store["wa:last_inbound:972501234567"][1] == WHATSAPP_WINDOW_TTL_SECONDS
    assert wa.is_window_open("972501234567") is True

    # Open window -> native text, audio, and interactive HITL buttons
    res_text = await wa.send_text("972501234567", "שלום!")
    assert res_text["message_type"] == "text"
    res_audio = await wa.send_audio("972501234567", link="https://example.com/brief.ogg")
    assert res_audio["message_type"] == "audio"
    res_hitl = await wa.send_hitl_buttons("972501234567", "act_99", "אשר החזר Stripe?", header="HITL v2")
    assert res_hitl["message_type"] == "interactive"
    buttons = res_hitl["payload"]["interactive"]["action"]["buttons"]
    assert buttons[0]["reply"]["id"] == "hitl_approve:act_99"
    assert buttons[1]["reply"]["id"] == "hitl_reject:act_99"

    # Advance clock past 24h -> window closes -> automatic template fallback
    now[0] += WHATSAPP_WINDOW_TTL_SECONDS + 10
    assert wa.is_window_open("972501234567") is False
    res_expired = await wa.send_hitl_buttons("972501234567", "act_100", "פעולה דחופה")
    assert res_expired["message_type"] == "template"
    assert res_expired["payload"]["template"]["name"] == "ops_morning_brief"


def test_gateway_whatsapp_webhook_get_and_post_forwarding(monkeypatch: pytest.MonkeyPatch) -> None:
    forwarded_calls: list[dict[str, Any]] = []

    class MockAsyncClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> MockAsyncClient:
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def request(
            self,
            method: str,
            url: str,
            params: Any = None,
            headers: dict[str, str] | None = None,
            content: bytes = b"",
        ) -> httpx.Response:
            forwarded_calls.append(
                {
                    "method": method,
                    "url": url,
                    "params": dict(params) if params else {},
                    "headers": headers or {},
                    "content": content,
                }
            )
            if method == "GET":
                return httpx.Response(200, text="gw_challenge_42", headers={"content-type": "text/plain"})
            return httpx.Response(
                200,
                json={"ok": True, "source": "whatsapp", "processed": [{"type": "text"}]},
                headers={"content-type": "application/json"},
            )

    monkeypatch.setattr(httpx, "AsyncClient", MockAsyncClient)
    gw_client = TestClient(gateway_main.app)

    get_resp = gw_client.get(
        "/api/v1/webhooks/whatsapp",
        params={"hub.mode": "subscribe", "hub.verify_token": "tok", "hub.challenge": "gw_challenge_42"},
    )
    assert get_resp.status_code == 200
    assert get_resp.text == "gw_challenge_42"
    assert forwarded_calls[0]["method"] == "GET"
    assert forwarded_calls[0]["url"].endswith("/api/v1/notifications/whatsapp/webhook")
    assert forwarded_calls[0]["params"]["hub.challenge"] == "gw_challenge_42"

    raw_body = json.dumps(_meta_webhook_payload([])).encode("utf-8")
    post_resp = gw_client.post(
        "/api/v1/webhooks/whatsapp",
        content=raw_body,
        headers={"Content-Type": "application/json", "X-Hub-Signature-256": "sha256=abc123"},
    )
    assert post_resp.status_code == 200
    assert post_resp.json()["source"] == "whatsapp"
    assert forwarded_calls[1]["method"] == "POST"
    assert forwarded_calls[1]["headers"].get("x-hub-signature-256") == "sha256=abc123"
    assert forwarded_calls[1]["content"] == raw_body
