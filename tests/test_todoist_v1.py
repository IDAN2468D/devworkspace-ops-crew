"""Offline unit tests for direct Read-Only Todoist API v1 connector."""

from __future__ import annotations

from contextlib import AsyncExitStack
from unittest.mock import MagicMock, patch

import pytest

from services.ops_agent_service.config import OpsAgentSettings
from services.ops_agent_service.mcp_connectors_lifeops import LifeOpsMCPBundle
from services.ops_agent_service.todoist_client import (
    TODOIST_API_V1_BASE,
    todoist_get_projects,
    todoist_get_tasks,
)


def test_todoist_get_tasks_calls_api_v1_and_wraps_untrusted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TODOIST_API_TOKEN", "test-token")
    fake_resp = MagicMock()
    fake_resp.json.return_value = {
        "results": [{"id": "t1", "content": "Ship Phase 14", "priority": 4, "due": {"date": "2026-12-17"}}]
    }
    fake_resp.raise_for_status.return_value = None

    with patch("services.ops_agent_service.todoist_client.httpx.get", return_value=fake_resp) as mock_get:
        out = todoist_get_tasks(filter_str="today", limit=10)

    mock_get.assert_called_once()
    assert mock_get.call_args.args[0] == f"{TODOIST_API_V1_BASE}/tasks/filter"
    assert "Ship Phase 14" in out
    assert "live_api_v1" in out


def test_todoist_get_tasks_unconfigured_returns_safe_json(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TODOIST_API_TOKEN", raising=False)
    out = todoist_get_tasks()
    assert "unconfigured" in out


def test_todoist_get_projects_calls_api_v1(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TODOIST_API_TOKEN", "test-token")
    fake_resp = MagicMock()
    fake_resp.json.return_value = {"results": [{"id": "p1", "name": "Inbox", "color": "blue"}]}
    fake_resp.raise_for_status.return_value = None

    with patch("services.ops_agent_service.todoist_client.httpx.get", return_value=fake_resp) as mock_get:
        out = todoist_get_projects(limit=5)

    assert mock_get.call_args.args[0] == f"{TODOIST_API_V1_BASE}/projects"
    assert "Inbox" in out


@pytest.mark.asyncio
async def test_lifeops_bundle_uses_todoist_v1_toolkit_when_token_set() -> None:
    bundle = LifeOpsMCPBundle()
    settings = OpsAgentSettings(use_real_mcp=True, todoist_api_token="tok-live", mcp_todoist_cmd="")
    async with AsyncExitStack() as stack:
        await bundle.connect(stack, settings)
    assert bundle.todoist is not None
    assert "todoist" in bundle.active_servers()
