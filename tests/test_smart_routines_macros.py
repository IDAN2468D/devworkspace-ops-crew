"""Unit tests for Smart Routines & Context Macros (/macro + MCP tool #51)."""

from __future__ import annotations

import json
from typing import Any

import pytest
from pydantic import ValidationError

from services.mcp_server_service.tools_macros import preview_context_macro
from services.mcp_server_service.tools_pc_bridge import InMemoryPCBridgeClient
from services.mcp_server_service.tools_registry import TOOL_REGISTRY
from services.notification_service.services.macro_catalog import (
    DEFAULT_MACROS,
    load_macro_catalog,
    parse_custom_macros_strict,
)
from services.notification_service.services.macro_commands import handle_macro_command
from services.notification_service.services.phone_bridge import InMemoryPhoneBridgeClient
from shared.events_topics import ALL_TOPICS, TOPIC_MACRO_EXECUTED
from shared.rbac import Role
from shared.schemas_macro import MacroDefinition, MacroStepSpec


class _FakeBus:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    async def publish(self, *, topic: str, event_type: str, key: str, payload: dict[str, Any]) -> None:
        self.events.append({"topic": topic, "event_type": event_type, "key": key, "payload": payload})


def _make_sender() -> tuple[list[dict[str, Any]], Any]:
    sent: list[dict[str, Any]] = []

    async def _send(chat_id: str, text: str, reply_markup: dict[str, Any] | None = None) -> None:
        sent.append({"chat_id": chat_id, "text": text, "reply_markup": reply_markup})

    return sent, _send


def test_default_catalog_and_strict_reject_shell_step() -> None:
    assert {"work", "focus", "drive", "dev_review", "chill"}.issubset(DEFAULT_MACROS.keys())
    assert TOPIC_MACRO_EXECUTED in ALL_TOPICS
    assert "preview_context_macro" in TOOL_REGISTRY
    assert len(TOOL_REGISTRY) == 71

    bad_json = json.dumps({
        "evil": {
            "description": "attempt shell",
            "steps": [{"kind": "shell_exec", "target": "rm -rf /"}],
        }
    })
    with pytest.raises(ValidationError):
        parse_custom_macros_strict(bad_json)
    loaded = load_macro_catalog(bad_json)
    assert "evil" not in loaded
    assert "work" in loaded


@pytest.mark.asyncio
async def test_macro_list_and_preview_dry_run_no_side_effects() -> None:
    sent, send_fn = _make_sender()
    res_list = await handle_macro_command("1001", "list", user_role=Role.VIEWER, send_fn=send_fn)
    assert res_list["ok"] is True
    assert res_list["type"] == "macro_list"
    assert "work" in res_list["macros"]

    res_prev = await handle_macro_command("1001", "preview work", user_role=Role.VIEWER, send_fn=send_fn)
    assert res_prev["ok"] is True
    assert res_prev["mode"] == "dry_run"
    assert res_prev["report"]["total_steps"] == 5
    assert all(s["status"] == "dry_run" for s in res_prev["report"]["steps"])
    assert len(sent) == 2

    res_404 = await handle_macro_command("1001", "preview nonexistent", user_role=Role.VIEWER, send_fn=send_fn)
    assert res_404["ok"] is False
    assert res_404["error"] == "macro_not_found"


@pytest.mark.asyncio
async def test_macro_run_rejects_non_admin_with_403() -> None:
    sent, send_fn = _make_sender()
    bus = _FakeBus()
    phone = InMemoryPhoneBridgeClient()
    res = await handle_macro_command(
        "1002", "run chill", user_role=Role.VIEWER, phone_client=phone, event_bus=bus, send_fn=send_fn
    )
    assert res["ok"] is False
    assert res["status_code"] == 403
    assert res["error"] == "forbidden_admin_only"
    assert phone.launched_apps == []
    assert bus.events == []
    assert "403" in sent[0]["text"]


@pytest.mark.asyncio
async def test_macro_run_admin_executes_hitl_android_and_publishes_kafka() -> None:
    sent, send_fn = _make_sender()
    bus = _FakeBus()
    phone = InMemoryPhoneBridgeClient()
    pc = InMemoryPCBridgeClient()
    hitl_calls: list[dict[str, Any]] = []

    async def _hitl(payload: dict[str, Any]) -> dict[str, Any]:
        hitl_calls.append(payload)
        return {"action_id": "act_macro_01", "status": "pending"}

    res = await handle_macro_command(
        "1003", "run chill", user_role=Role.ADMIN, requested_by="idan",
        pc_client=pc, phone_client=phone, hitl_enqueuer=_hitl, event_bus=bus, send_fn=send_fn,
    )
    assert res["ok"] is True
    assert res["mode"] == "live"
    report = res["report"]
    assert report["pending_hitl"] == 1
    assert report["succeeded"] == 1
    assert report["blocked"] == 0
    assert report["event_published"] is True
    assert len(hitl_calls) == 1
    assert hitl_calls[0]["payload"]["app_name"] == "spotify"
    assert phone.launched_apps == ["youtube"]
    assert len(bus.events) == 1
    assert bus.events[0]["topic"] == TOPIC_MACRO_EXECUTED


@pytest.mark.asyncio
async def test_macro_blocks_unallowlisted_apps_without_invoking_bridges() -> None:
    _, send_fn = _make_sender()
    phone = InMemoryPhoneBridgeClient()
    hitl_calls: list[dict[str, Any]] = []

    async def _hitl(payload: dict[str, Any]) -> dict[str, Any]:
        hitl_calls.append(payload)
        return {"action_id": "should_not_happen"}

    custom = {
        "unsafe_test": MacroDefinition(
            name="unsafe_test",
            description="custom test with blocked apps",
            steps=[
                MacroStepSpec(kind="pc_open", target="cmd", label="blocked pc"),
                MacroStepSpec(kind="phone_open", target="bank_app", label="blocked phone"),
            ],
        )
    }
    res = await handle_macro_command(
        "1004", "run unsafe_test", user_role=Role.ADMIN, catalog=custom,
        phone_client=phone, hitl_enqueuer=_hitl, send_fn=send_fn,
    )
    assert res["ok"] is False
    assert res["report"]["blocked"] == 2
    assert all(s["status"] == "blocked" and s["detail"] == "app_not_allowed" for s in res["report"]["steps"])
    assert hitl_calls == []
    assert phone.launched_apps == []


def test_mcp_tool_preview_context_macro_read_only() -> None:
    listed = preview_context_macro()
    assert listed["ok"] is True
    assert listed["mode"] == "list"
    assert listed["read_only"] is True
    assert listed["count"] >= 5

    prev = preview_context_macro(macro_name="drive")
    assert prev["ok"] is True
    assert prev["mode"] == "dry_run"
    assert prev["read_only"] is True
    assert prev["total_steps"] == 3

    missing = preview_context_macro(macro_name="nonexistent")
    assert missing["ok"] is False
    assert missing["error"] == "macro_not_found"
