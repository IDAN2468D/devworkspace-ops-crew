import inspect
import time
from typing import Any

from fastapi import FastAPI, HTTPException, Request

from services.mcp_server_service.config import get_mcp_server_settings
from services.mcp_server_service.tools_dev import (
    db_readonly_query,
    jira_query_or_create,
    run_targeted_tests,
)
from services.mcp_server_service.tools_ops import (
    enqueue_hitl_action,
    manage_scheduled_job,
    read_hitl_pending_resource,
    read_metrics_summary_resource,
    read_specs_list_resource,
    search_workspace_hybrid,
)
from shared.auth_utils import DEFAULT_ROLE, decode_jwt_token
from shared.errors import register_error_handlers
from shared.observability import register_observability
from shared.rbac import check_mcp_tool_permission, check_permission
from shared.tracing import init_tracing

settings = get_mcp_server_settings()

app = FastAPI(
    title="DevWorkspace Custom MCP Server",
    version="2.0.0",
    description="Streamable HTTP / JSON-RPC 2.0 MCP Server exposing Ops & Dev Lifecycle tools and resources",
)
metrics_registry = register_observability(app, settings.service_name)
register_error_handlers(app, settings.service_name)
init_tracing(app, settings.service_name)


def _tool_spec(fn: Any, description: str, props: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {
        "fn": fn,
        "description": description,
        "inputSchema": {"type": "object", "properties": props, "required": required or []},
    }


TOOL_REGISTRY: dict[str, dict[str, Any]] = {
    "search_workspace_hybrid": _tool_spec(
        search_workspace_hybrid,
        "Hybrid RRF search over Elasticsearch + ChromaDB SPEC docs",
        {"query": {"type": "string"}, "top_k": {"type": "integer", "default": 5}},
        ["query"],
    ),
    "enqueue_hitl_action": _tool_spec(
        enqueue_hitl_action,
        "Enqueue a write action in hitl-service for human approval",
        {"action_type": {"type": "string"}, "payload": {"type": "object"}, "reason": {"type": "string"}},
        ["action_type", "payload", "reason"],
    ),
    "manage_scheduled_job": _tool_spec(
        manage_scheduled_job,
        "List, create, trigger, or delete scheduled jobs in scheduler-service",
        {"operation": {"type": "string"}, "cron": {"type": "string"}, "task_prompt": {"type": "string"}, "job_id": {"type": "string"}},
        ["operation"],
    ),
    "jira_query_or_create": _tool_spec(
        jira_query_or_create,
        "Query Jira issues (read-only) or enqueue Jira creation through HITL",
        {"action": {"type": "string"}, "jql": {"type": "string"}, "issue_payload": {"type": "object"}},
        ["action"],
    ),
    "db_readonly_query": _tool_spec(
        db_readonly_query,
        "Execute a validated SELECT-only SQL query with enforced LIMIT and 3s timeout",
        {"sql": {"type": "string"}, "max_limit": {"type": "integer", "default": 50}},
        ["sql"],
    ),
    "run_targeted_tests": _tool_spec(
        run_targeted_tests,
        "Run pytest restricted to tests/ and return concise pass/fail summary",
        {"test_path": {"type": "string", "default": "tests/test_hitl.py"}},
    ),
}

RESOURCE_REGISTRY: dict[str, dict[str, Any]] = {
    "workspace://specs/list": {"fn": read_specs_list_resource, "description": "Indexed SPEC documents"},
    "workspace://hitl/pending": {"fn": read_hitl_pending_resource, "description": "Pending HITL actions"},
    "workspace://metrics/summary": {"fn": read_metrics_summary_resource, "description": "Audit & metrics summary"},
}


def _verify_mcp_auth(request: Request, tool_name: str | None = None) -> dict[str, Any] | None:
    if not settings.auth_required:
        return None
    auth_header = request.headers.get("authorization", "")
    if not auth_header.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Bearer JWT required for MCP Server")
    claims = decode_jwt_token(auth_header[7:].strip(), settings.jwt_secret_key, settings.jwt_algorithm)
    role = str(claims.get("role") or DEFAULT_ROLE)
    if tool_name is not None:
        if not check_mcp_tool_permission(role, tool_name):
            raise HTTPException(status_code=403, detail=f"Role '{role}' is forbidden from MCP tool '{tool_name}'")
    elif not check_permission(role, request.method, request.url.path) and request.url.path not in ("/mcp", "/api/v1/mcp-server/rpc"):
        raise HTTPException(status_code=403, detail=f"Role '{role}' is forbidden from {request.method} {request.url.path}")
    return claims


async def _invoke_tool(name: str, arguments: dict[str, Any]) -> Any:
    entry = TOOL_REGISTRY.get(name)
    if not entry:
        raise HTTPException(status_code=404, detail=f"Unknown MCP tool '{name}'")
    t0 = time.perf_counter()
    status_label = "ok"
    try:
        res = entry["fn"](**arguments)
        return await res if inspect.isawaitable(res) else res
    except (ValueError, FileNotFoundError) as exc:
        status_label = "client_error"
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        status_label = "error"
        raise HTTPException(status_code=502, detail=f"MCP tool '{name}' failed: {exc}") from exc
    finally:
        metrics_registry.observe_custom_latency(
            "mcp_tool_latency_seconds",
            "Latency of Custom MCP Server tool executions in seconds.",
            {"service": settings.service_name, "tool": name, "status": status_label},
            time.perf_counter() - t0,
        )


@app.get("/health")
def health() -> dict[str, Any]:
    return {
        "service": settings.service_name,
        "status": "ok",
        "transport": settings.transport,
        "tools_count": len(TOOL_REGISTRY),
        "resources_count": len(RESOURCE_REGISTRY),
    }


@app.get("/api/v1/mcp-server/tools")
def list_tools(request: Request) -> dict[str, Any]:
    _verify_mcp_auth(request)
    return {"tools": [{"name": k, "description": v["description"], "inputSchema": v["inputSchema"]} for k, v in TOOL_REGISTRY.items()]}


@app.post("/api/v1/mcp-server/tools/{tool_name}")
async def call_tool_rest(tool_name: str, body: dict[str, Any], request: Request) -> dict[str, Any]:
    _verify_mcp_auth(request, tool_name=tool_name)
    return {"tool": tool_name, "result": await _invoke_tool(tool_name, body)}


@app.get("/api/v1/mcp-server/resources")
async def read_resource_rest(request: Request, uri: str | None = None) -> dict[str, Any]:
    _verify_mcp_auth(request)
    if not uri:
        return {"resources": [{"uri": k, "description": v["description"]} for k, v in RESOURCE_REGISTRY.items()]}
    entry = RESOURCE_REGISTRY.get(uri)
    if not entry:
        raise HTTPException(status_code=404, detail=f"Unknown MCP resource '{uri}'")
    return await entry["fn"]()


@app.post("/mcp")
@app.post("/api/v1/mcp-server/rpc")
async def mcp_jsonrpc(payload: dict[str, Any], request: Request) -> dict[str, Any]:
    """Streamable HTTP JSON-RPC 2.0 endpoint for external MCP clients (Cursor/Claude Code)."""
    req_id = payload.get("id")
    method = str(payload.get("method") or "")
    params = payload.get("params") or {}
    _verify_mcp_auth(request, tool_name=str(params.get("name") or "") if method == "tools/call" else None)

    if method == "initialize":
        result: Any = {
            "protocolVersion": "2024-11-05",
            "serverInfo": {"name": settings.service_name, "version": "2.0.0"},
            "capabilities": {"tools": {}, "resources": {}},
        }
    elif method == "tools/list":
        result = {"tools": [{"name": k, "description": v["description"], "inputSchema": v["inputSchema"]} for k, v in TOOL_REGISTRY.items()]}
    elif method == "tools/call":
        result = {"content": await _invoke_tool(str(params.get("name") or ""), params.get("arguments") or {})}
    elif method == "resources/list":
        result = {"resources": [{"uri": k, "description": v["description"]} for k, v in RESOURCE_REGISTRY.items()]}
    elif method == "resources/read":
        uri = str(params.get("uri") or "")
        entry = RESOURCE_REGISTRY.get(uri)
        if not entry:
            raise HTTPException(status_code=404, detail=f"Unknown MCP resource '{uri}'")
        result = await entry["fn"]()
    else:
        raise HTTPException(status_code=400, detail=f"Unsupported MCP method '{method}'")

    return {"jsonrpc": "2.0", "id": req_id, "result": result}
