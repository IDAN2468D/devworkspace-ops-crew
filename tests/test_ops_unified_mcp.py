from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from services.mcp_server_service import server as mcp_server
from services.mcp_server_service import tools_ops as mcp_tools_ops
from services.ops_agent_service import main as ops_main
from services.ops_agent_service import tools as ops_tools
from services.ops_agent_service.config import OpsAgentSettings
from services.ops_agent_service.mcp_client import (
    MCPRecursionError,
    UnifiedMCPClient,
    is_mcp_recursion_origin,
    mcp_request_context,
)
from services.ops_agent_service.mcp_connectors import UnifiedMCPClient as ExportedUnifiedMCPClient
from services.ops_agent_service.mcp_connectors import build_mcp_bundle
from shared.observability import correlation_id_ctx
from shared.tracing import parse_traceparent


def test_config_and_exports_defaults():
    cfg = OpsAgentSettings()
    assert cfg.use_unified_mcp_gateway is True
    assert cfg.custom_mcp_url.startswith("http://")
    assert ExportedUnifiedMCPClient is UnifiedMCPClient


@pytest.mark.asyncio
async def test_unified_mcp_client_injects_headers_and_traceparent():
    captured_headers: dict[str, str] = {}
    captured_body: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured_headers.update({k.lower(): v for k, v in request.headers.items()})
        captured_body.update(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            200,
            json={"jsonrpc": "2.0", "id": captured_body["id"], "result": {"content": {"ok": True}}},
        )

    transport = httpx.MockTransport(handler)
    client = UnifiedMCPClient(base_url="http://mcp-gateway.test", transport=transport)

    corr_tok = correlation_id_ctx.set("corr-12345")
    try:
        with mcp_request_context(tenant_id="acme-corp", authorization="Bearer secret-jwt"):
            res = await client.call_tool("search_workspace_hybrid", {"query": "hitl", "top_k": 3})
    finally:
        correlation_id_ctx.reset(corr_tok)

    assert res == {"ok": True}
    assert captured_body["jsonrpc"] == "2.0"
    assert captured_body["method"] == "tools/call"
    assert captured_body["params"] == {
        "name": "search_workspace_hybrid",
        "arguments": {"query": "hitl", "top_k": 3},
    }
    assert captured_headers["x-tenant-id"] == "acme-corp"
    assert captured_headers["x-correlation-id"] == "corr-12345"
    assert captured_headers["authorization"] == "Bearer secret-jwt"
    assert captured_headers["x-mcp-caller"] == "ops-agent"
    assert parse_traceparent(captured_headers["traceparent"]) is not None


def test_full_flow_search_hybrid_via_real_mcp_server_asgi(monkeypatch: pytest.MonkeyPatch):
    """Integration flow: ops-agent tools.search_hybrid_specs -> mcp-server-service (/mcp) -> search-service."""
    monkeypatch.setattr(mcp_server.settings, "auth_required", False)
    monkeypatch.setattr(ops_tools.settings, "use_unified_mcp_gateway", True)

    search_calls: list[dict[str, Any]] = []

    async def fake_search_hybrid(query: str, top_k: int = 5) -> dict[str, Any]:
        search_calls.append({"query": query, "top_k": top_k})
        return {"hits": [{"doc_id": "spec-1", "score": 0.99, "query": query}], "total": 1}

    monkeypatch.setitem(
        mcp_server.TOOL_REGISTRY["search_workspace_hybrid"],
        "fn",
        fake_search_hybrid,
    )
    monkeypatch.setattr(mcp_tools_ops, "search_workspace_hybrid", fake_search_hybrid)

    asgi_client = UnifiedMCPClient(
        base_url="http://mcp-server-service:8008",
        transport=httpx.ASGITransport(app=mcp_server.app),
    )
    monkeypatch.setattr(ops_tools, "_unified_mcp_client", asgi_client)

    raw = ops_tools.search_hybrid_specs("hitl gate policy", top_k=3)
    parsed = json.loads(raw)
    assert parsed["total"] == 1
    assert parsed["hits"][0]["doc_id"] == "spec-1"
    assert search_calls == [{"query": "hitl gate policy", "top_k": 3}]


def test_full_flow_index_doc_to_rag_via_unified_mcp_gateway(monkeypatch: pytest.MonkeyPatch):
    """Integration flow: ops-agent tools.index_doc_to_rag -> UnifiedMCPClient -> rag-service tool."""
    monkeypatch.setattr(ops_tools.settings, "use_unified_mcp_gateway", True)
    seen_rpc: list[dict[str, Any]] = []

    def gateway_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/mcp"
        assert request.headers.get("x-mcp-caller") == "ops-agent"
        body = json.loads(request.content.decode("utf-8"))
        seen_rpc.append(body)
        args = body["params"]["arguments"]
        return httpx.Response(
            200,
            json={
                "jsonrpc": "2.0",
                "id": body["id"],
                "result": {
                    "content": {
                        "doc_id": args["doc_id"],
                        "chunks_indexed": 4,
                    }
                },
            },
        )

    client = UnifiedMCPClient(
        base_url="http://mcp-server-service:8008",
        transport=httpx.MockTransport(gateway_handler),
    )
    monkeypatch.setattr(ops_tools, "_unified_mcp_client", client)

    msg = ops_tools.index_doc_to_rag("doc-42", "Unified SPEC", "content here", project="ops")
    assert "Indexed 'Unified SPEC' (doc-42) via rag-service (4 chunks)." == msg
    assert seen_rpc[0]["params"]["name"] == "index_spec_document"
    assert seen_rpc[0]["params"]["arguments"] == {
        "doc_id": "doc-42",
        "title": "Unified SPEC",
        "content": "content here",
        "project": "ops",
    }


def test_fallback_to_direct_http_when_flag_disabled_or_gateway_down(
    monkeypatch: pytest.MonkeyPatch,
):
    direct_calls: list[tuple[str, str]] = []

    def fake_get(url: str, **kwargs: Any) -> httpx.Response:
        direct_calls.append(("GET", url))
        return httpx.Response(200, json={"source": "direct-search"}, request=httpx.Request("GET", url))

    def fake_post(url: str, **kwargs: Any) -> httpx.Response:
        direct_calls.append(("POST", url))
        return httpx.Response(
            200,
            json={"chunks_indexed": 2},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(ops_tools.httpx, "get", fake_get)
    monkeypatch.setattr(ops_tools.httpx, "post", fake_post)

    # Case 1: feature flag disabled
    monkeypatch.setattr(ops_tools.settings, "use_unified_mcp_gateway", False)
    assert json.loads(ops_tools.search_hybrid_specs("alpha"))["source"] == "direct-search"
    assert "2 chunks" in ops_tools.index_doc_to_rag("d1", "T1", "body")
    assert len(direct_calls) == 2

    # Case 2: feature flag enabled, but gateway raises ConnectError -> safe fallback
    def failing_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("MCP gateway unreachable", request=request)

    monkeypatch.setattr(ops_tools.settings, "use_unified_mcp_gateway", True)
    monkeypatch.setattr(
        ops_tools,
        "_unified_mcp_client",
        UnifiedMCPClient(
            base_url="http://mcp-server-service:8008",
            transport=httpx.MockTransport(failing_handler),
        ),
    )
    assert json.loads(ops_tools.search_hybrid_specs("beta"))["source"] == "direct-search"
    assert "2 chunks" in ops_tools.index_doc_to_rag("d2", "T2", "body")
    assert len(direct_calls) == 4


def test_recursion_guard_blocks_nested_invoke_ops_crew(monkeypatch: pytest.MonkeyPatch):
    """X-MCP-Origin: mcp-server-service propagates into context and blocks recursive invoke_ops_crew."""
    observed: dict[str, Any] = {}

    class _FakeRunner:
        model = SimpleNamespace(id="gemini-test")

        async def arun(self, prompt: str) -> Any:
            observed["recursion_origin"] = is_mcp_recursion_origin()
            observed["prompt"] = prompt
            client = UnifiedMCPClient(base_url="http://mcp-server-service:8008")
            with pytest.raises(MCPRecursionError):
                await client.call_tool("invoke_ops_crew", {"prompt": "loop forever"})
            return SimpleNamespace(content="Handled safely without recursion")

    async def _no_pending() -> list[Any]:
        return []

    monkeypatch.setattr(ops_main, "_fetch_pending_actions", _no_pending)
    monkeypatch.setattr(ops_main, "build_ops_supervisor", lambda _bundle: _FakeRunner())
    monkeypatch.setattr(ops_main, "build_fast_ops_agent", lambda _bundle: _FakeRunner())

    with TestClient(ops_main.app) as client:
        # First hop from mcp-server-service succeeds, with recursion guard active inside
        resp = client.post(
            "/api/v1/ops/run",
            json={"prompt": "בדוק סטטוס מערכת", "session_id": "mcp-rec-1"},
            headers={"X-MCP-Origin": "mcp-server-service", "X-Tenant-ID": "tenant-a"},
        )
        assert resp.status_code == 200
        assert "Handled safely" in resp.json()["supervisor_output"]
        assert observed["recursion_origin"] is True
        assert "invoke_ops_crew" in observed["prompt"]

        # Second hop carrying both X-MCP-Origin: mcp-server-service and X-MCP-Caller: ops-agent -> 409
        blocked = client.post(
            "/api/v1/ops/run",
            json={"prompt": "recursive loop", "session_id": "mcp-rec-2"},
            headers={
                "X-MCP-Origin": "mcp-server-service",
                "X-MCP-Caller": "ops-agent",
            },
        )
        assert blocked.status_code == 409
        assert "Recursive invoke_ops_crew" in blocked.json()["detail"]


@pytest.mark.asyncio
async def test_mcp_bundle_connect_initializes_unified_client():
    bundle = build_mcp_bundle()
    await bundle.connect()
    try:
        assert bundle.custom_mcp_url.startswith("http://")
        assert isinstance(bundle.unified_client, UnifiedMCPClient)
    finally:
        await bundle.close()
