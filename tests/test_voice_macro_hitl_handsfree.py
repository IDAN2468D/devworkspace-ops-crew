"""Tests for Phase 26 voice-macro-and-hitl-handsfree (MCP #60)."""

from __future__ import annotations

import pytest

from services.mcp_server_service.tools_registry import TOOL_REGISTRY, check_tool_role_permission
from services.mcp_server_service.tools_voice_handsfree import voice_dispatch_macro
from services.voice_agent.tools_handsfree import decide_voice_hitl, dispatch_voice_macro
from shared.events_topics import TOPIC_VOICE_HANDSFREE_EXECUTED


@pytest.mark.asyncio
async def test_unconfirmed_voice_macro_requires_confirmation() -> None:
    called = False

    async def _runner(_name: str, **_kwargs) -> dict:
        nonlocal called
        called = True
        return {"ok": True}

    res = await dispatch_voice_macro(macro_name="focus_mode", confirmed=False, role="admin", macro_runner_fn=_runner)
    assert res["ok"] is False
    assert res["status"] == "confirmation_required"
    assert res["requires_confirmation"] is True
    assert res["voice_readback_he"]
    assert called is False


@pytest.mark.asyncio
async def test_confirmed_voice_macro_executes_and_emits_metadata_only() -> None:
    events: list[dict] = []

    async def _runner(name: str, **_kwargs) -> dict:
        return {"ok": True, "steps": [{"index": 1, "target": name, "status": "ok"}]}

    res = await dispatch_voice_macro(
        macro_name="focus_mode", confirmed=True, role="admin",
        macro_runner_fn=_runner, event_bus=events,
    )
    assert res["ok"] is True
    assert res["status"] == "executed"
    assert res["event_published"] is True
    assert len(events) == 1
    assert events[0]["topic"] == TOPIC_VOICE_HANDSFREE_EXECUTED
    assert events[0]["payload"]["macro_name"] == "focus_mode"
    assert "transcript" not in events[0]["payload"]


@pytest.mark.asyncio
async def test_voice_macro_non_admin_execute_blocked() -> None:
    res = await dispatch_voice_macro(macro_name="focus_mode", confirmed=True, role="developer")
    assert res["ok"] is False
    assert res["error_code"] == "FORBIDDEN_ROLE"


@pytest.mark.asyncio
async def test_decide_voice_hitl_rbac_and_critical_code() -> None:
    denied = await decide_voice_hitl(
        action_id="act-42", decision="approve", risk_level="HIGH", confirmed=True, role="developer",
    )
    assert denied["ok"] is False
    assert denied["error_code"] == "FORBIDDEN_ROLE"

    missing_code = await decide_voice_hitl(
        action_id="act-99", decision="approve", risk_level="CRITICAL", confirmed=True, role="admin", confirmation_code="",
    )
    assert missing_code["ok"] is False
    assert missing_code["error_code"] == "CRITICAL_CONFIRMATION_REQUIRED"

    events: list[dict] = []
    ok_res = await decide_voice_hitl(
        action_id="act-9988", decision="approve", risk_level="CRITICAL",
        confirmed=True, role="admin", confirmation_code="9988", event_bus=events,
    )
    assert ok_res["ok"] is True
    assert ok_res["status"] == "decided"
    assert events[0]["topic"] == TOPIC_VOICE_HANDSFREE_EXECUTED


@pytest.mark.asyncio
async def test_mcp_voice_dispatch_macro_tool_60() -> None:
    assert "voice_dispatch_macro" in TOOL_REGISTRY
    assert check_tool_role_permission("operator", "voice_dispatch_macro") is True
    assert check_tool_role_permission("admin", "voice_dispatch_macro") is True
    assert check_tool_role_permission("viewer", "voice_dispatch_macro") is False

    preview = await voice_dispatch_macro(action="preview", macro_name="morning_work")
    assert preview["ok"] is True
    assert preview["dry_run"] is True
    assert preview["steps"]
    assert preview["voice_readback_he"]
