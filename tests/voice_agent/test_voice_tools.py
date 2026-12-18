"""Tests for Voice Agent tools, MCPTaskBridge fallbacks, and SQLite task persistence."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest

from services.mcp_server_service import tools_voice_tasks
from services.voice_agent.mcp_bridge import MCPTaskBridge
from services.voice_agent.tools import create_workspace_task, run_personal_or_ops_request


@pytest.mark.asyncio
async def test_create_workspace_task_rejects_unconfirmed_without_calling_bridge() -> None:
    bridge = AsyncMock(spec=MCPTaskBridge)
    res = await create_workspace_task(
        title="לתקן צינור CI",
        description="כשל בבדיקת lint",
        priority="high",
        project="ops",
        confirmed=False,
        bridge=bridge,
    )
    assert res["ok"] is False
    assert res["status"] == "confirmation_required"
    assert res["requires_confirmation"] is True
    bridge.create_workspace_task.assert_not_awaited()


@pytest.mark.asyncio
async def test_create_workspace_task_forwards_payload_when_confirmed() -> None:
    captured: dict[str, Any] = {}

    def _handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["headers"] = dict(request.headers)
        captured["body"] = request.read().decode("utf-8")
        return httpx.Response(
            200,
            json={"result": {"task_id": "TASK-AB12CD", "status": "created"}},
        )

    transport = httpx.MockTransport(_handler)
    async with httpx.AsyncClient(transport=transport) as client:
        bridge = MCPTaskBridge(base_url="http://mcp-gw.local:8000", client=client)
        res = await create_workspace_task(
            title="לעדכן מיגרציות DB",
            description="להריץ alembic upgrade head",
            priority="critical",
            project="backend",
            confirmed=True,
            bridge=bridge,
            telegram_chat_id=1001,
        )

    assert res["ok"] is True
    assert res["status"] == "created"
    assert res["task_id"] == "TASK-AB12CD"
    assert captured["url"] == "http://mcp-gw.local:8000/api/v1/mcp-server/tools/create_workspace_task"
    assert captured["headers"]["x-mcp-caller"] == "voice-agent"
    assert captured["headers"]["x-user-role"] == "developer"
    assert captured["headers"]["x-tenant-id"] == "default"
    assert '"priority":"critical"' in captured["body"].replace(" ", "")
    assert '"project":"backend"' in captured["body"].replace(" ", "")
    assert '"telegram_chat_id":"1001"' in captured["body"].replace(" ", "")


@pytest.mark.asyncio
async def test_create_workspace_task_hebrew_fallback_on_connect_error() -> None:
    def _fail_connect(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Connection refused", request=request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(_fail_connect)) as client:
        bridge = MCPTaskBridge(base_url="http://mcp-gw.local:8000", client=client)
        res = await create_workspace_task(
            title="בדיקת גיבוי",
            confirmed=True,
            bridge=bridge,
        )

    assert res["ok"] is False
    assert res["error"] == "unreachable"
    assert "אינו זמין" in res["message"]


@pytest.mark.asyncio
async def test_create_workspace_task_hebrew_fallback_on_http_500() -> None:
    def _server_error(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="Internal Server Error", request=request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(_server_error)) as client:
        bridge = MCPTaskBridge(base_url="http://mcp-gw.local:8000", client=client)
        res = await create_workspace_task(
            title="בדיקת שגיאת שרת",
            confirmed=True,
            bridge=bridge,
        )

    assert res["ok"] is False
    assert res["error"] == "http_error"
    assert res["status_code"] == 500
    assert "500" in res["message"]
    assert "שגיאה" in res["message"]


@pytest.mark.asyncio
async def test_mcp_voice_tasks_sqlite_persistence_across_reopens(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_file = tmp_path / "voice_tasks.db"
    monkeypatch.setenv("VOICE_TASKS_DB_PATH", str(db_file))
    monkeypatch.setenv("KAFKA_ENABLED", "false")
    monkeypatch.setenv("VOICE_ROUTE_TO_APEV", "false")
    monkeypatch.setattr(tools_voice_tasks, "_EVENT_BUS", None)

    created = await tools_voice_tasks.create_workspace_task(
        title="לבדוק עומס על Redis",
        description="ניטור זיכרון ב-production",
        priority="high",
        project="infra",
        telegram_chat_id="1001",
    )
    assert created["status"] == "created"
    assert created["task_id"].startswith("TASK-")
    assert db_file.exists()

    # Query via fresh SQLite connection (re-open) and verify persistence
    listed = await tools_voice_tasks.list_recent_tasks(limit=10, project="infra")
    assert listed["count"] == 1
    row = listed["tasks"][0]
    assert row["task_id"] == created["task_id"]
    assert row["title"] == "לבדוק עומס על Redis"
    assert row["priority"] == "high"
    assert row["project"] == "infra"
    assert row["source"] == "voice_webrtc"
    assert row["telegram_chat_id"] == "1001"

    other_project = await tools_voice_tasks.list_recent_tasks(limit=10, project="other")
    assert other_project["count"] == 0


@pytest.mark.asyncio
async def test_run_personal_or_ops_request_read_and_hitl_gate() -> None:
    captured: list[dict[str, Any]] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        captured.append({"url": str(request.url), "body": request.read().decode("utf-8")})
        return httpx.Response(200, json={"result": {"response": "יש לך 2 מיילים חדשים."}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as client:
        bridge = MCPTaskBridge(base_url="http://mcp-gw.local:8000", client=client)

        read_res = await run_personal_or_ops_request(
            "תראי לי את המיילים האחרונים מ-Gmail",
            is_mutating=False,
            bridge=bridge,
            telegram_chat_id=1001,
        )
        assert read_res["ok"] is True
        assert captured[-1]["url"].endswith("/api/v1/mcp-server/tools/invoke_ops_crew")
        assert '"fast_mode":true' in captured[-1]["body"].replace(" ", "")

        blocked = await run_personal_or_ops_request(
            "שלחי מייל לדני לגבי הפגישה",
            is_mutating=True,
            confirmed=False,
            bridge=bridge,
        )
        assert blocked["ok"] is False
        assert blocked["requires_confirmation"] is True
        assert len(captured) == 1

        allowed = await run_personal_or_ops_request(
            "שלחי מייל לדני לגבי הפגישה",
            is_mutating=True,
            confirmed=True,
            bridge=bridge,
        )
        assert allowed["ok"] is True
        assert len(captured) == 2
