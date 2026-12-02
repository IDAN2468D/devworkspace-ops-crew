import inspect
import time
from typing import Any

from fastapi import FastAPI, HTTPException, Request

from services.mcp_server_service import prompts as mcp_prompts
from services.mcp_server_service import resources as mcp_resources
from services.mcp_server_service import tools_registry as mcp_tools
from services.mcp_server_service.config import get_mcp_server_settings
from services.mcp_server_service.resources import RESOURCE_REGISTRY
from services.mcp_server_service.tools_registry import TOOL_REGISTRY
from shared.auth_utils import DEFAULT_ROLE, DEFAULT_TENANT_ID, decode_jwt_token
from shared.errors import register_error_handlers
from shared.observability import register_observability
from shared.rbac import check_mcp_tool_permission, check_permission, parse_role
from shared.tracing import init_tracing

settings = get_mcp_server_settings()
app = FastAPI(
    title="DevWorkspace Custom MCP Server",
    version="2.1.0",
    description="Unified MCP Gateway (Streamable HTTP / JSON-RPC 2.0) exposing Ops & Dev tools, prompts, and resources",
)
metrics_registry = register_observability(app, settings.service_name)
register_error_handlers(app, settings.service_name)
init_tracing(app, settings.service_name)


def _resolve_caller(request: Request) -> str:
    return "ops-agent" if request.headers.get("x-mcp-caller", "").strip().lower() == "ops-agent" else "external"


def _verify_mcp_auth(
    request: Request, *, tool_name: str | None = None, arguments: dict[str, Any] | None = None
) -> tuple[str, str]:
    tenant_id = request.headers.get("x-tenant-id", "").strip() or DEFAULT_TENANT_ID
    role = parse_role(request.headers.get("x-user-role") or DEFAULT_ROLE).value
    if settings.auth_required:
        auth_header = request.headers.get("authorization", "")
        if not auth_header.lower().startswith("bearer "):
            raise HTTPException(status_code=401, detail="Bearer JWT required for MCP Server")
        claims = decode_jwt_token(auth_header[7:].strip(), settings.jwt_secret_key, settings.jwt_algorithm)
        role = parse_role(claims.get("role") or DEFAULT_ROLE).value
        tenant_id = str(claims.get("tenant_id") or tenant_id)
        if tool_name is None and request.url.path not in ("/mcp", "/api/v1/mcp-server/rpc"):
            if not check_permission(role, request.method, request.url.path):
                raise HTTPException(status_code=403, detail=f"Role '{role}' is forbidden from {request.method} {request.url.path}")
    if tool_name is not None:
        if not check_mcp_tool_permission(role, tool_name) or not mcp_tools.check_tool_role_permission(role, tool_name, arguments):
            raise HTTPException(status_code=403, detail=f"Role '{role}' is forbidden from MCP tool '{tool_name}'")
    return role, tenant_id


async def _invoke_tool(
    name: str, arguments: dict[str, Any], *, caller: str = "external", role: str = DEFAULT_ROLE, tenant_id: str = DEFAULT_TENANT_ID
) -> Any:
    entry = mcp_tools.get_tool_entry(name)
    if not entry:
        raise HTTPException(status_code=404, detail=f"Unknown MCP tool '{name}'")
    fn, call_kwargs = entry["fn"], dict(arguments)
    params = inspect.signature(fn).parameters
    if "tenant_id" in params and "tenant_id" not in call_kwargs:
        call_kwargs["tenant_id"] = tenant_id
    if "caller_role" in params and "caller_role" not in call_kwargs:
        call_kwargs["caller_role"] = role
    t0, status_label = time.perf_counter(), "ok"
    try:
        res = fn(**call_kwargs)
        return await res if inspect.isawaitable(res) else res
    except PermissionError as exc:
        status_label = "forbidden"
        raise HTTPException(status_code=403, detail=str(exc)) from exc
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
            {"service": settings.service_name, "tool": name, "status": status_label, "caller": caller},
            time.perf_counter() - t0,
        )


async def _read_resource_with_metrics(uri: str, *, role: str, tenant_id: str) -> dict[str, Any]:
    template, status_label = uri, "ok"
    try:
        template, result = await mcp_resources.read_resource(uri, role=role, tenant_id=tenant_id)
        return result
    except PermissionError as exc:
        status_label = "forbidden"
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except LookupError as exc:
        status_label = "not_found"
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    finally:
        metrics_registry.inc_counter(
            "mcp_resource_reads_total", "Total number of Custom MCP Server resource reads.",
            {"service": settings.service_name, "template": template, "status": status_label},
        )


def _get_prompt_with_metrics(name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    status_label = "ok"
    try:
        return mcp_prompts.get_prompt(name, arguments)
    except LookupError as exc:
        status_label = "not_found"
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        status_label = "client_error"
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        metrics_registry.inc_counter(
            "mcp_prompt_requests_total", "Total number of Custom MCP Server prompt requests.",
            {"service": settings.service_name, "prompt_name": name, "status": status_label},
        )


@app.get("/health")
def health() -> dict[str, Any]:
    return {
        "service": settings.service_name, "status": "ok", "transport": settings.transport,
        "tools_count": len(TOOL_REGISTRY), "resources_count": len(RESOURCE_REGISTRY),
        "resource_templates_count": len(mcp_resources.RESOURCE_TEMPLATES), "prompts_count": len(mcp_prompts.PROMPT_REGISTRY),
    }


@app.get("/api/v1/mcp-server/tools")
def list_tools(request: Request) -> dict[str, Any]:
    _verify_mcp_auth(request)
    return {"tools": mcp_tools.list_tool_definitions()}


@app.post("/api/v1/mcp-server/tools/{tool_name}")
async def call_tool_rest(tool_name: str, body: dict[str, Any], request: Request) -> dict[str, Any]:
    role, tenant_id = _verify_mcp_auth(request, tool_name=tool_name, arguments=body)
    res = await _invoke_tool(tool_name, body, caller=_resolve_caller(request), role=role, tenant_id=tenant_id)
    return {"tool": tool_name, "result": res}


@app.get("/api/v1/mcp-server/resources")
async def read_resource_rest(request: Request, uri: str | None = None) -> dict[str, Any]:
    role, tenant_id = _verify_mcp_auth(request)
    if not uri:
        return {"resources": mcp_resources.list_static_resources(), "resourceTemplates": mcp_resources.list_resource_templates()}
    return await _read_resource_with_metrics(uri, role=role, tenant_id=tenant_id)


@app.get("/api/v1/mcp-server/prompts")
def list_prompts_rest(request: Request) -> dict[str, Any]:
    _verify_mcp_auth(request)
    return {"prompts": mcp_prompts.list_prompts()}


@app.post("/api/v1/mcp-server/prompts/{prompt_name}")
def get_prompt_rest(prompt_name: str, body: dict[str, Any], request: Request) -> dict[str, Any]:
    _verify_mcp_auth(request)
    return _get_prompt_with_metrics(prompt_name, body)


@app.post("/mcp")
@app.post("/api/v1/mcp-server/rpc")
async def mcp_jsonrpc(payload: dict[str, Any], request: Request) -> dict[str, Any]:
    """Streamable HTTP JSON-RPC 2.0 endpoint for internal agents and external MCP clients."""
    req_id, method, params = payload.get("id"), str(payload.get("method") or ""), payload.get("params") or {}
    is_tool_call = method == "tools/call"
    role, tenant_id = _verify_mcp_auth(
        request,
        tool_name=str(params.get("name") or "") if is_tool_call else None,
        arguments=(params.get("arguments") or {}) if is_tool_call else None,
    )
    if method == "initialize":
        result: Any = {"protocolVersion": "2024-11-05", "serverInfo": {"name": settings.service_name, "version": "2.1.0"}, "capabilities": {"tools": {}, "resources": {}, "prompts": {}}}
    elif method == "tools/list":
        result = {"tools": mcp_tools.list_tool_definitions()}
    elif is_tool_call:
        result = {"content": await _invoke_tool(str(params.get("name") or ""), params.get("arguments") or {}, caller=_resolve_caller(request), role=role, tenant_id=tenant_id)}
    elif method == "resources/list":
        result = {"resources": mcp_resources.list_static_resources()}
    elif method == "resources/templates/list":
        result = {"resourceTemplates": mcp_resources.list_resource_templates()}
    elif method == "resources/read":
        result = await _read_resource_with_metrics(str(params.get("uri") or ""), role=role, tenant_id=tenant_id)
    elif method == "prompts/list":
        result = {"prompts": mcp_prompts.list_prompts()}
    elif method == "prompts/get":
        result = _get_prompt_with_metrics(str(params.get("name") or ""), params.get("arguments") or {})
    else:
        raise HTTPException(status_code=400, detail=f"Unsupported MCP method '{method}'")
    return {"jsonrpc": "2.0", "id": req_id, "result": result}
