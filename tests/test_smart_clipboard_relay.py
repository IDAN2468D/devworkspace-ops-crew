"""Unit tests for Feature #1: smart-clipboard-relay (Zero-Trust volatile TTL buffer)."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient

from services.local_pc_bridge.clipboard_executors import (
    VolatileClipboardStore,
    contains_raw_secret,
    get_clipboard_text,
    set_clipboard_text,
)
from services.local_pc_bridge.clipboard_router import router as clipboard_router
from services.mcp_server_service.tools_clipboard import clipboard_relay
from services.mcp_server_service.tools_registry import TOOL_REGISTRY
from services.notification_service.services.clipboard_commands import handle_clip_command
from shared.events_topics import ALL_TOPICS, TOPIC_CLIPBOARD_RELAYED
from shared.rbac import Role
from shared.rbac_matrix import _ADMIN_ONLY_TOOLS, _WEBHOOK_RESTRICTED_TOOLS


class _FakeBus:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    async def publish(self, *, topic: str, event_type: str, key: str, payload: dict[str, Any]) -> None:
        self.events.append({"topic": topic, "event_type": event_type, "key": key, "payload": payload})


def test_clipboard_topic_rbac_and_registry() -> None:
    assert TOPIC_CLIPBOARD_RELAYED == "clipboard.relayed"
    assert TOPIC_CLIPBOARD_RELAYED in ALL_TOPICS
    assert "clipboard_relay" in TOOL_REGISTRY
    assert "clipboard_relay" in _ADMIN_ONLY_TOOLS
    assert "clipboard_relay" in _WEBHOOK_RESTRICTED_TOOLS
    assert len(TOOL_REGISTRY) == 59


def test_clipboard_blocks_raw_secrets_and_allows_safe_text() -> None:
    store = VolatileClipboardStore()
    secret_text = "token=sk-1234567890abcdef1234567890"
    assert contains_raw_secret(secret_text) is True

    blocked = set_clipboard_text(secret_text, store=store)
    assert blocked.ok is False
    assert blocked.status == "blocked"
    assert blocked.error == "secret_detected"
    assert store.get() == ""

    ok_res = set_clipboard_text("hello devworkspace clip", store=store, ttl_seconds=60)
    assert ok_res.ok is True
    assert ok_res.status == "ok"
    assert ok_res.char_count == len("hello devworkspace clip")

    got = get_clipboard_text(store=store)
    assert got.ok is True
    assert got.status == "ok"
    assert got.text == "hello devworkspace clip"


def test_clipboard_dry_run_and_size_limit() -> None:
    store = VolatileClipboardStore()
    dry = set_clipboard_text("dry run payload", dry_run=True, store=store)
    assert dry.ok is True
    assert dry.status == "dry_run"
    assert store.get() == ""

    huge = set_clipboard_text("x" * 10000, store=store)
    assert huge.ok is False
    assert huge.error == "text_too_large"


def test_handle_clip_command_rbac_and_metadata_only_kafka() -> None:
    sent: list[str] = []
    store = VolatileClipboardStore()
    bus = _FakeBus()

    async def fake_send(_chat_id: str, text: str) -> None:
        sent.append(text)

    denied = asyncio.run(
        handle_clip_command(
            "chat-1",
            "get",
            user_role=Role.VIEWER,
            store=store,
            event_bus=bus,
            send_fn=fake_send,
        )
    )
    assert denied["ok"] is False
    assert denied["status_code"] == 403
    assert bus.events == []

    secret_val = "ghp_ABCDEFGH1234567890"
    blocked = asyncio.run(
        handle_clip_command(
            "chat-1",
            f"set {secret_val}",
            user_role=Role.ADMIN,
            store=store,
            event_bus=bus,
            send_fn=fake_send,
        )
    )
    assert blocked["ok"] is False
    assert blocked["error"] == "secret_detected"

    ok_set = asyncio.run(
        handle_clip_command(
            "chat-1",
            "set hello-relay-pr-75",
            user_role=Role.ADMIN,
            store=store,
            event_bus=bus,
            send_fn=fake_send,
        )
    )
    assert ok_set["ok"] is True
    assert len(bus.events) == 1
    evt_payload = bus.events[0]["payload"]
    assert bus.events[0]["topic"] == TOPIC_CLIPBOARD_RELAYED
    assert "text" not in evt_payload
    assert "hello-relay-pr-75" not in str(evt_payload)


def test_clipboard_router_and_mcp_tool() -> None:
    test_app = FastAPI()
    test_app.include_router(clipboard_router)
    client = TestClient(test_app)

    r_set = client.post("/pc/clipboard", json={"action": "set", "text": "snippet-42", "dry_run": True})
    assert r_set.status_code == 200
    assert r_set.json()["status"] == "dry_run"

    r_bad = client.post("/pc/clipboard", json={"action": "set", "text": "sk-abcdefghijkl123456"})
    assert r_bad.status_code == 403
    assert "raw API key" in r_bad.json()["detail"]

    mcp_bad_target = clipboard_relay(action="send", text="hi", target_device="toaster")
    assert mcp_bad_target["ok"] is False
    assert mcp_bad_target["error"] == "invalid_target_device"

    mcp_dry = clipboard_relay(action="set", text="safe text", target_device="pc", dry_run=True)
    assert mcp_dry["ok"] is True
    assert mcp_dry["status"] == "dry_run"
