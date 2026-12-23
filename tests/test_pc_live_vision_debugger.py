"""Tests for pc-live-vision-debugger (sensitive window block, HITL, redaction, MCP #58)."""

from __future__ import annotations

import pytest

from services.local_pc_bridge.security_guard import is_sensitive_window_title
from services.mcp_server_service.tools_registry import TOOL_REGISTRY
from services.mcp_server_service.tools_vision_debug import pc_vision_debug
from services.ops_agent_service.agents_vision_debug import (
    diagnose_pc_screen,
    is_vision_debug_prompt,
    publish_vision_diagnosed_event,
)
from shared.events_topics import ALL_TOPICS, TOPIC_PC_VISION_DIAGNOSED
from shared.rbac_matrix import _ADMIN_ONLY_TOOLS, _WEBHOOK_RESTRICTED_TOOLS
from shared.schemas_vision_debug import VisionDebugRequest


def test_registry_rbac_and_topic_wired():
    assert "pc_vision_debug" in TOOL_REGISTRY
    assert "pc_vision_debug" in _ADMIN_ONLY_TOOLS
    assert "pc_vision_debug" in _WEBHOOK_RESTRICTED_TOOLS
    assert TOPIC_PC_VISION_DIAGNOSED in ALL_TOPICS


def test_sensitive_window_title_blocking():
    for title in ("Bitwarden Vault", "1Password - Personal", "KeePass", "Chrome - Incognito", "Edge InPrivate", "Edit .env - VSCode"):
        blocked, kw = is_sensitive_window_title(title)
        assert blocked is True
        assert kw is not None

    ok, kw = is_sensitive_window_title("Windows Terminal - PowerShell")
    assert ok is False
    assert kw is None


def test_vision_debug_prompt_detection():
    assert is_vision_debug_prompt("מה השגיאה על המסך שלי?") is True
    assert is_vision_debug_prompt("Explain terminal error") is True
    assert is_vision_debug_prompt("What is the weather in Tel Aviv?") is False


def test_mcp_tool_58_blocks_sensitive_window_and_requires_hitl():
    non_admin = pc_vision_debug(prompt="explain error", caller_role="viewer")
    assert non_admin["ok"] is False
    assert non_admin["status_code"] == 403

    blocked = pc_vision_debug(prompt="explain error", window_title="Bitwarden - Chrome", caller_role="admin")
    assert blocked["ok"] is False
    assert blocked["error"] == "sensitive_window_blocked"

    hitl = pc_vision_debug(prompt="explain error", window_title="Windows Terminal", dry_run=False, hitl_approved=False, caller_role="admin")
    assert hitl["status"] == "hitl_required"
    assert hitl["hitl_required"] is True

    dry_ok = pc_vision_debug(
        prompt="explain terminal error", window_title="Windows Terminal", copy_fix_to_clipboard=True, dry_run=True, caller_role="admin",
    )
    assert dry_ok["ok"] is True
    assert dry_ok["status"] == "dry_run"
    assert dry_ok["summary"]
    assert dry_ok["suggested_fix"]
    assert dry_ok["copied_to_clipboard"] is True


@pytest.mark.asyncio
async def test_secret_redaction_and_metadata_only_kafka_event():
    req = VisionDebugRequest(prompt="explain error", window_title="Terminal", dry_run=True)
    diag = diagnose_pc_screen(
        req,
        caller_role="admin",
        extracted_screen_text="Error key=ghp_1234567890abcdefghijklmnop",
    )
    assert "ghp_1234567890" not in diag.root_cause

    published: list[tuple[str, dict]] = []

    class _FakeBus:
        async def publish(self, *, topic: str, event_type: str, key: str, payload: dict):
            published.append((topic, payload))

    ok = await publish_vision_diagnosed_event(_FakeBus(), diag, tenant_id="t1")
    assert ok is True
    assert published[0][0] == TOPIC_PC_VISION_DIAGNOSED
    assert "image_base64" not in published[0][1]
