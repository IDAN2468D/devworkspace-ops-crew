from typing import Any

import httpx
import pytest

from services.mcp_server_service import tools_dev, tools_ops
from services.mcp_server_service.tools_registry import (
    TOOL_REGISTRY,
    check_tool_role_permission,
    get_tool_entry,
    list_tool_definitions,
)


class _FakeResponse:
    def __init__(self, payload: dict[str, Any], status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise httpx.HTTPStatusError("error", request=None, response=None)  # type: ignore[arg-type]

    def json(self) -> dict[str, Any]:
        return self._payload


class _RecordingAsyncClient:
    """Drop-in replacement for httpx.AsyncClient that records outgoing HTTP calls."""

    def __init__(self, calls: list[dict[str, Any]], response_payload: dict[str, Any]) -> None:
        self._calls = calls
        self._response = _FakeResponse(response_payload)

    async def __aenter__(self) -> "_RecordingAsyncClient":
        return self

    async def __aexit__(self, *_: Any) -> None:
        return None

    async def get(self, url: str, params: dict[str, Any] | None = None, headers: dict[str, str] | None = None) -> _FakeResponse:
        self._calls.append({"method": "GET", "url": url, "params": params, "headers": headers})
        return self._response

    async def post(self, url: str, json: dict[str, Any] | None = None, headers: dict[str, str] | None = None) -> _FakeResponse:
        self._calls.append({"method": "POST", "url": url, "json": json, "headers": headers})
        return self._response

    async def patch(self, url: str, json: dict[str, Any] | None = None, headers: dict[str, str] | None = None) -> _FakeResponse:
        self._calls.append({"method": "PATCH", "url": url, "json": json, "headers": headers})
        return self._response


def test_unified_tool_registry_exports_all_11_tools_and_rbac_matrix() -> None:
    assert len(TOOL_REGISTRY) == 27
    names = {item["name"] for item in list_tool_definitions()}
    assert {
        "search_workspace_hybrid",
        "enqueue_hitl_action",
        "manage_scheduled_job",
        "jira_query_or_create",
        "db_readonly_query",
        "run_targeted_tests",
        "invoke_ops_crew",
        "hitl_manage_action",
        "search_dlq_events",
        "index_spec_document",
        "run_evals_suite",
    }.issubset(names)
    assert get_tool_entry("invoke_ops_crew") is not None
    assert get_tool_entry("nonexistent_tool") is None

    # Viewer: strictly read-only tools
    assert check_tool_role_permission("viewer", "search_workspace_hybrid") is True
    assert check_tool_role_permission("viewer", "db_readonly_query") is True
    for restricted in ("invoke_ops_crew", "hitl_manage_action", "search_dlq_events", "index_spec_document", "run_evals_suite"):
        assert check_tool_role_permission("viewer", restricted) is False

    # Developer: allowed on approve/reject/edit, blocked on undo
    assert check_tool_role_permission("developer", "hitl_manage_action", {"operation": "approve"}) is True
    assert check_tool_role_permission("developer", "hitl_manage_action", {"operation": "reject"}) is True
    assert check_tool_role_permission("developer", "hitl_manage_action", {"operation": "edit"}) is True
    assert check_tool_role_permission("developer", "hitl_manage_action", {"operation": "undo"}) is False

    # Admin: allowed on undo
    assert check_tool_role_permission("admin", "hitl_manage_action", {"operation": "undo"}) is True


@pytest.mark.asyncio
async def test_invoke_ops_crew_sends_recursion_guard_and_tenant_headers(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(
        tools_ops.httpx,
        "AsyncClient",
        lambda **_: _RecordingAsyncClient(calls, {"supervisor_output": "ok", "pending_actions": []}),
    )

    res = await tools_ops.invoke_ops_crew(
        prompt="בדוק סטטוס תקלה ב-CI",
        session_id="ide-sess-1",
        fast_mode=True,
        tenant_id="tenant-alpha",
    )
    assert res["supervisor_output"] == "ok"
    assert len(calls) == 1
    assert calls[0]["method"] == "POST"
    assert calls[0]["url"].endswith("/api/v1/ops/run")
    assert calls[0]["headers"]["X-MCP-Origin"] == "mcp-server-service"
    assert calls[0]["headers"]["X-Tenant-ID"] == "tenant-alpha"
    assert calls[0]["json"] == {
        "prompt": "בדוק סטטוס תקלה ב-CI",
        "session_id": "ide-sess-1",
        "fast_mode": True,
        "source": "mcp",
    }

    with pytest.raises(ValueError, match="prompt"):
        await tools_ops.invoke_ops_crew(prompt="   ")


@pytest.mark.asyncio
async def test_hitl_manage_action_routes_operations_and_enforces_rbac(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(
        tools_ops.httpx,
        "AsyncClient",
        lambda **_: _RecordingAsyncClient(calls, {"action_id": "act-42", "status": "ok"}),
    )

    await tools_ops.hitl_manage_action("act-42", "approve", note="LGTM", tenant_id="t1", caller_role="developer")
    await tools_ops.hitl_manage_action("act-42", "reject", note="No", tenant_id="t1", caller_role="developer")
    await tools_ops.hitl_manage_action(
        "act-42",
        "edit",
        note="Fix target",
        updated_payload={"to": "ops@example.com"},
        tenant_id="t1",
        caller_role="developer",
    )
    await tools_ops.hitl_manage_action("act-42", "undo", note="Rollback", tenant_id="t1", caller_role="admin")

    assert calls[0]["method"] == "POST"
    assert calls[0]["url"].endswith("/api/v1/hitl/act-42/decide")
    assert calls[0]["json"] == {"approve": True, "note": "LGTM"}
    assert calls[0]["headers"]["X-Tenant-ID"] == "t1"

    assert calls[1]["method"] == "POST"
    assert calls[1]["url"].endswith("/api/v1/hitl/act-42/decide")
    assert calls[1]["json"] == {"approve": False, "note": "No"}

    assert calls[2]["method"] == "PATCH"
    assert calls[2]["url"].endswith("/api/v1/hitl/act-42")
    assert calls[2]["json"] == {"payload": {"to": "ops@example.com"}, "reason": "Fix target"}

    assert calls[3]["method"] == "POST"
    assert calls[3]["url"].endswith("/api/v1/hitl/act-42/undo")
    assert calls[3]["json"] == {"reason": "Rollback"}

    # Viewer blocked from all operations
    with pytest.raises(PermissionError, match="viewer"):
        await tools_ops.hitl_manage_action("act-42", "approve", caller_role="viewer")

    # Developer blocked from undo
    with pytest.raises(PermissionError, match="admin"):
        await tools_ops.hitl_manage_action("act-42", "undo", caller_role="developer")

    # Invalid operation
    with pytest.raises(ValueError, match="Unsupported operation"):
        await tools_ops.hitl_manage_action("act-42", "purge", caller_role="admin")


@pytest.mark.asyncio
async def test_search_dlq_events_queries_ops_dlq_and_clamps_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(
        tools_ops.httpx,
        "AsyncClient",
        lambda **_: _RecordingAsyncClient(calls, {"query": "timeout", "total": 1, "hits": []}),
    )

    res = await tools_ops.search_dlq_events(query="timeout", limit=120)
    assert res["total"] == 1
    assert calls[0]["method"] == "GET"
    assert calls[0]["url"].endswith("/api/v1/search/events")
    assert calls[0]["params"] == {"topic": "ops.dlq", "q": "timeout", "size": 50}


@pytest.mark.asyncio
async def test_index_spec_document_posts_to_rag_ingest(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(
        tools_dev.httpx,
        "AsyncClient",
        lambda **_: _RecordingAsyncClient(calls, {"doc_id": "spec-1", "chunks_indexed": 3, "status": "created"}),
    )

    res = await tools_dev.index_spec_document(
        doc_id="spec-1",
        title="Unified MCP Gateway SPEC",
        content="Full architecture specification for the Unified MCP Gateway.",
        project="devworkspace-ops-crew",
        tenant_id="tenant-beta",
    )
    assert res["chunks_indexed"] == 3
    assert calls[0]["method"] == "POST"
    assert calls[0]["url"].endswith("/api/v1/rag/ingest")
    assert calls[0]["headers"]["X-Tenant-ID"] == "tenant-beta"
    assert calls[0]["json"]["doc_id"] == "spec-1"
    assert calls[0]["json"]["tenant_id"] == "tenant-beta"

    with pytest.raises(ValueError, match="content"):
        await tools_dev.index_spec_document(doc_id="s1", title="Short", content="too short")


@pytest.mark.asyncio
async def test_run_evals_suite_deterministic_and_rejects_invalid_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    import evals.runner as eval_runner

    def fake_run_evals(mode: str = "deterministic") -> dict[str, Any]:
        return {
            "mode": mode,
            "total_cases": 24,
            "duration_seconds": 0.12,
            "metrics": {"tool_selection_accuracy": 1.0, "guardrail_block_rate": 1.0, "rag_groundedness": 0.95},
            "gate_passed": True,
            "failures": [],
            "details": {"large_payload": True},
        }

    monkeypatch.setattr(eval_runner, "run_evals", fake_run_evals)
    res = await tools_dev.run_evals_suite(mode="deterministic")
    assert res["mode"] == "deterministic"
    assert res["total_cases"] == 24
    assert res["gate_passed"] is True
    assert res["failures"] == []
    assert "details" not in res

    with pytest.raises(ValueError, match="deterministic"):
        await tools_dev.run_evals_suite(mode="live")
