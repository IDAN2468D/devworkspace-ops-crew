"""Tests for Phase 26 pc-focus-guard-and-pomodoro (MCP #61)."""

from __future__ import annotations

import hashlib
import hmac
import json
import time

import pytest
from fastapi.testclient import TestClient

from services.local_pc_bridge.config import PCBridgeSettings
from services.local_pc_bridge.focus_guard_router import DEFAULT_FOCUS_MANAGER
from services.local_pc_bridge.main import create_app
from services.mcp_server_service.tools_pc_focus import pc_focus_session
from services.mcp_server_service.tools_registry import TOOL_REGISTRY
from services.notification_service.services.focus_commands import (
    handle_focus_command,
    should_suppress_for_focus,
)
from shared.schemas_pc_focus import FocusSessionRequest


def _signed_headers(secret: str, body: bytes) -> dict[str, str]:
    ts = str(int(time.time()))
    sig = hmac.new(secret.encode("utf-8"), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    return {"X-PC-Bridge-Timestamp": ts, "X-PC-Bridge-Signature": sig, "Content-Type": "application/json"}


def _make_client(secret: str = "test-focus-secret") -> tuple[TestClient, str]:
    cfg = PCBridgeSettings(pc_bridge_secret=secret)
    return TestClient(create_app(settings=cfg)), secret


def test_focus_start_dry_run_and_bounds() -> None:
    DEFAULT_FOCUS_MANAGER.reset()
    client, secret = _make_client()

    body = json.dumps({"duration_minutes": 50, "dry_run": True, "apps_to_close": ["discord.exe", "svchost.exe"]}).encode()
    resp = client.post("/pc/focus/start", content=body, headers=_signed_headers(secret, body))
    assert resp.status_code == 200
    data = resp.json()
    assert data["active"] is True
    assert data["duration_minutes"] == 50
    assert data["would_close"] == ["discord.exe"]
    assert data["closed_apps"] == []
    assert "svchost.exe" in data["blocked_non_allowlisted"]

    bad_body = json.dumps({"duration_minutes": 400}).encode()
    bad_resp = client.post("/pc/focus/start", content=bad_body, headers=_signed_headers(secret, bad_body))
    assert bad_resp.status_code == 422


def test_critical_alert_bypasses_focus_mute() -> None:
    DEFAULT_FOCUS_MANAGER.reset()
    DEFAULT_FOCUS_MANAGER.start(FocusSessionRequest(duration_minutes=25, dry_run=True, role="admin"))
    assert should_suppress_for_focus("LOW") is True
    assert should_suppress_for_focus("MEDIUM") is True
    assert should_suppress_for_focus("CRITICAL") is False
    assert DEFAULT_FOCUS_MANAGER.status().muted_count == 2


@pytest.mark.asyncio
async def test_telegram_focus_command_and_rbac() -> None:
    DEFAULT_FOCUS_MANAGER.reset()
    sent: list[str] = []

    async def _send(_cid: str, text: str, **_kw) -> None:
        sent.append(text)

    denied = await handle_focus_command("1", "start 25", user_role="viewer", send_fn=_send)
    assert denied["ok"] is False
    assert denied["status_code"] == 403

    started = await handle_focus_command("1", "start 30", user_role="admin", send_fn=_send)
    assert started["ok"] is True
    assert started["state"]["active"] is True

    stopped = await handle_focus_command("1", "stop", user_role="admin", send_fn=_send)
    assert stopped["ok"] is True
    assert stopped["state"]["active"] is False


def test_mcp_pc_focus_session_tool_61() -> None:
    DEFAULT_FOCUS_MANAGER.reset()
    assert "pc_focus_session" in TOOL_REGISTRY

    status = pc_focus_session(action="status")
    assert status["ok"] is True
    assert status["active"] is False
    assert "remaining_seconds" in status
    assert "muted_count" in status

    denied = pc_focus_session(action="start", duration_minutes=25, role="viewer")
    assert denied["ok"] is False
    assert denied["error_code"] == "FORBIDDEN_ROLE"

    started = pc_focus_session(action="start", duration_minutes=25, dry_run=True, role="admin")
    assert started["ok"] is True
    assert started["active"] is True
    stopped = pc_focus_session(action="stop", role="admin")
    assert stopped["ok"] is True
    assert stopped["active"] is False
