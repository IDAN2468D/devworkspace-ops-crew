"""Tests for command-center-live-sse-hitl (SSE stream, admin HITL, quick macros, MCP #56)."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from services.api_gateway import main as gateway_main
from services.mcp_server_service.tools_command_center import command_center_snapshot
from services.mcp_server_service.tools_registry import TOOL_REGISTRY
from shared.rbac_matrix import _PHASE25_READ_ONLY_MCP_TOOLS


def test_mcp_tool_56_registered_and_snapshot():
    assert "command_center_snapshot" in TOOL_REGISTRY
    assert "command_center_snapshot" in _PHASE25_READ_ONLY_MCP_TOOLS
    snap = command_center_snapshot(pending_hitl_count=3, pc_bridge_online=True, active_alerts_count=1)
    assert snap["ok"] is True
    assert snap["read_only"] is True
    assert snap["pending_hitl_count"] == 3
    assert snap["pc_bridge_online"] is True
    assert snap["active_alerts_count"] == 1


def test_sse_stream_emits_safe_snapshot_event(monkeypatch: pytest.MonkeyPatch):
    async def _fake_get(self, url: str, **_kw: Any) -> httpx.Response:
        return httpx.Response(200, json={"items": [{"action_id": "a1"}]}, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx.AsyncClient, "get", _fake_get)
    with TestClient(gateway_main.app) as client:
        resp = client.get("/api/v1/command-center/stream?max_events=1&interval_seconds=0.05")
    assert resp.status_code == 200
    assert "text/event-stream" in resp.headers["content-type"]
    data_lines = [ln[6:] for ln in resp.text.splitlines() if ln.startswith("data: ")]
    assert len(data_lines) == 1
    payload = json.loads(data_lines[0])
    assert "services" in payload
    assert "pc_bridge_online" in payload
    assert payload["pending_hitl_count"] == 1
    assert "clipboard_text" not in payload
    assert "text" not in (payload.get("clipboard_meta") or {})


def test_hitl_decision_requires_admin_and_forwards_for_admin(monkeypatch: pytest.MonkeyPatch):
    with TestClient(gateway_main.app) as client:
        denied = client.post(
            "/api/v1/command-center/hitl/act-1/decision",
            json={"decision": "approve"},
            headers={"X-User-Role": "viewer"},
        )
    assert denied.status_code == 403
    assert "forbidden_admin_only" in denied.text

    with TestClient(gateway_main.app) as client:
        dev_denied = client.post(
            "/api/v1/command-center/hitl/act-1/decision",
            json={"decision": "approve"},
            headers={"X-User-Role": "developer"},
        )
    assert dev_denied.status_code == 403

    captured: list[dict[str, Any]] = []

    async def _fake_post(self, url: str, **kw: Any) -> httpx.Response:
        captured.append({"url": url, "json": kw.get("json")})
        return httpx.Response(200, json={"action_id": "act-1", "status": "approved"}, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx.AsyncClient, "post", _fake_post)
    with TestClient(gateway_main.app) as client:
        ok = client.post(
            "/api/v1/command-center/hitl/act-1/decision",
            json={"decision": "approve", "note": "looks good"},
            headers={"X-User-Role": "admin"},
        )
    assert ok.status_code == 200
    assert ok.json()["ok"] is True
    assert ok.json()["decision"] == "approve"
    assert captured[0]["json"]["approve"] is True


def test_quick_macro_run_admin_and_dry_run():
    with TestClient(gateway_main.app) as client:
        denied = client.post(
            "/api/v1/command-center/macros/dev_mode/run",
            json={"dry_run": True},
            headers={"X-User-Role": "viewer"},
        )
        assert denied.status_code == 403

        resp = client.post(
            "/api/v1/command-center/macros/dev_mode/run",
            json={"dry_run": True},
            headers={"X-User-Role": "admin"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["ok"] is True
        assert body["status"] == "dry_run"
        assert body["macro_name"] == "dev_mode"
