import inspect
import time
from typing import Any

import jwt
from fastapi import FastAPI, HTTPException, Request, Response

from services.mcp_server_service import elicitation_store as mcp_elicit
from services.mcp_server_service import prompts as mcp_prompts
from services.mcp_server_service import protocol_2026 as mcp_2026
from services.mcp_server_service import resources as mcp_resources
from services.mcp_server_service import tasks_extension as mcp_tasks
from services.mcp_server_service import tools_registry as mcp_tools
from services.mcp_server_service.config import get_mcp_server_settings
from services.mcp_server_service.resources import RESOURCE_REGISTRY
from services.mcp_server_service.tools_registry import TOOL_REGISTRY
from shared.auth_utils import DEFAULT_ROLE, DEFAULT_TENANT_ID
from shared.errors import register_error_handlers
from shared.observability import register_observability
from shared.rbac import check_mcp_tool_permission, check_permission, parse_role
from shared.tracing import init_tracing

settings = get_mcp_server_settings()
app = FastAPI(title="DevWorkspace Custom MCP Server", version="2.2.0", description="Unified MCP Gateway (JSON-RPC 2.0 / MCP 2026-07-28)")
metrics_registry = register_observability(app, settings.service_name)
register_error_handlers(app, settings.service_name)
init_tracing(app, settings.service_name)


def _resolve_caller(request: Request) -> str:
    return "ops-agent" if request.headers.get("x-mcp-caller", "").strip().lower() == "ops-agent" else "external"
def _verify_mcp_auth(request: Request, *, tool_name: str | None = None, arguments: dict[str, Any] | None = None) -> tuple[str, str]:
    tenant_id = request.headers.get("x-tenant-id", "").strip() or DEFAULT_TENANT_ID
    role = parse_role(request.headers.get("x-user-role") or DEFAULT_ROLE).value
    if settings.auth_required:
        auth_header = request.headers.get("authorization", "")
        if not auth_header.lower().startswith("bearer "):
            raise HTTPException(status_code=401, detail="Bearer JWT required for MCP Server")
        try:
            claims = jwt.decode(auth_header[7:].strip(), settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])
        except jwt.PyJWTError as exc:
            raise HTTPException(status_code=401, detail="Invalid or expired JWT token") from exc
        tenant_id = str(claims.get("tenant_id") or "").strip()
        if not tenant_id:
            raise HTTPException(status_code=401, detail="JWT missing required tenant_id claim")
        role = parse_role(claims.get("role") or DEFAULT_ROLE).value
        if tool_name is None and request.url.path not in ("/mcp", "/api/v1/mcp-server/rpc"):
            if not check_permission(role, request.method, request.url.path):
                raise HTTPException(status_code=403, detail=f"Role '{role}' is forbidden from {request.method} {request.url.path}")
    if tool_name is not None:
        if not check_mcp_tool_permission(role, tool_name) or not mcp_tools.check_tool_role_permission(role, tool_name, arguments):
            raise HTTPException(status_code=403, detail=f"Role '{role}' is forbidden from MCP tool '{tool_name}'")
    return role, tenant_id


async def _invoke_tool(name: str, arguments: dict[str, Any], *, caller: str = "external", role: str = DEFAULT_ROLE, tenant_id: str = DEFAULT_TENANT_ID) -> Any:
    entry = mcp_tools.get_tool_entry(name)
    if not entry:
        raise HTTPException(status_code=404, detail=f"Unknown MCP tool '{name}'")
    fn, call_kwargs = entry["fn"], dict(arguments)
    params = inspect.signature(fn).parameters
    if "tenant_id" in params:
        _strict_tenant_tools = ("israel_lifeops_radar", "notebooklm_research_query", "exa_deep_tech_scout", "calcom_scheduling_bridge", "notebooklm_workspace_actions", "il_deals_hunter", "il_deals_intelligence", "contract_redline_audit", "career_interview_coach", *mcp_tools.PHASE35_STRICT_TENANT_TOOLS, *mcp_tools.PHASE36_STRICT_TENANT_TOOLS, *mcp_tools.PHASE38_STRICT_TENANT_TOOLS, *mcp_tools.PHASE39_STRICT_TENANT_TOOLS, *mcp_tools.PHASE40_STRICT_TENANT_TOOLS, *mcp_tools.PHASE41_STRICT_TENANT_TOOLS, *mcp_tools.PHASE42_STRICT_TENANT_TOOLS, *mcp_tools.PHASE43_STRICT_TENANT_TOOLS, *mcp_tools.PHASE46_STRICT_TENANT_TOOLS, *mcp_tools.PHASE48A_STRICT_TENANT_TOOLS, *mcp_tools.PHASE48B_STRICT_TENANT_TOOLS, *mcp_tools.PHASE49_STRICT_TENANT_TOOLS)
        if name in _strict_tenant_tools and settings.auth_required and "tenant_id" in call_kwargs:
            if str(call_kwargs["tenant_id"]).strip() != tenant_id:
                raise HTTPException(status_code=403, detail=f"Cross-tenant access denied for MCP tool '{name}'")
        if "tenant_id" not in call_kwargs or (name in _strict_tenant_tools and settings.auth_required):
            call_kwargs["tenant_id"] = tenant_id
    if "caller_role" in params:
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
            "mcp_tool_latency_seconds", "Latency of Custom MCP Server tool executions in seconds.",
            {"service": settings.service_name, "tool": name, "status": status_label, "caller": caller}, time.perf_counter() - t0,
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
        metrics_registry.inc_counter("mcp_resource_reads_total", "Total number of Custom MCP Server resource reads.", {"service": settings.service_name, "template": template, "status": status_label})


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
        metrics_registry.inc_counter("mcp_prompt_requests_total", "Total number of Custom MCP Server prompt requests.", {"service": settings.service_name, "prompt_name": name, "status": status_label})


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
    return {"tool": tool_name, "result": await _invoke_tool(tool_name, body, caller=_resolve_caller(request), role=role, tenant_id=tenant_id)}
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
async def mcp_jsonrpc(payload: dict[str, Any], request: Request, response: Response) -> dict[str, Any]:
    """Streamable HTTP JSON-RPC 2.0 endpoint (MCP 2024-11-05 & stateless 2026-07-28)."""
    req_id, method, params = payload.get("id"), str(payload.get("method") or ""), payload.get("params") or {}
    try:
        hdr_meta = mcp_2026.extract_and_validate_mcp_headers(request.headers, method, params)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    mcp_2026.apply_response_headers(response.headers, hdr_meta)
    is_tool_call = method == "tools/call"
    role, tenant_id = _verify_mcp_auth(request, tool_name=str(params.get("name") or "") if is_tool_call else None, arguments=(params.get("arguments") or {}) if is_tool_call else None)
    if method == "initialize":
        result: Any = mcp_2026.build_initialize_result(settings.service_name, str(hdr_meta["protocol_version"]))
    elif method == "server/discover":
        result = mcp_2026.build_server_discover(settings.service_name, tools_count=len(TOOL_REGISTRY), resources_count=len(RESOURCE_REGISTRY), prompts_count=len(mcp_prompts.PROMPT_REGISTRY))
    elif method in mcp_elicit.ELICITATION_RPC_METHODS or method in mcp_tasks.TASK_RPC_METHODS:
        try:
            result = await mcp_elicit.handle_elicitation_rpc(method, params, tenant_id=tenant_id, default_base_url=settings.elicitation_base_url) if method in mcp_elicit.ELICITATION_RPC_METHODS else mcp_tasks.handle_tasks_rpc(method, params, tenant_id=tenant_id)
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    elif method == "tools/list":
        result = mcp_2026.attach_cache_hints({"tools": mcp_tools.list_tool_definitions()}, method)
    elif is_tool_call:
        tool_name, tool_args = str(params.get("name") or ""), params.get("arguments") or {}
        mrtr_res = None
        if mcp_2026.is_stateless_2026(request.headers) or any(k in params for k in mcp_2026.MRTR_TRIGGER_KEYS):
            mrtr_res, tool_args = mcp_2026.evaluate_mrtr_tool_call(tool_name, tool_args, mcp_tools.get_tool_entry(tool_name), params)
            if mrtr_res and mrtr_res.get("resultType") == "input_required":
                elicit_state = await mcp_elicit.create_url_elicitation(tenant_id, f"{settings.elicitation_base_url.rstrip('/')}/{tool_name}", f"MRTR:{tool_name}", ttl_seconds=settings.elicitation_ttl_seconds)
                mrtr_res["requestState"] = elicit_state.model_dump(mode="json")
        result = mrtr_res if mrtr_res is not None else {"content": await _invoke_tool(tool_name, tool_args, caller=_resolve_caller(request), role=role, tenant_id=tenant_id)}
    elif method in ("resources/list", "resources/templates/list"):
        body = {"resources": mcp_resources.list_static_resources()} if method == "resources/list" else {"resourceTemplates": mcp_resources.list_resource_templates()}
        result = mcp_2026.attach_cache_hints(body, method)
    elif method == "resources/read":
        result = await _read_resource_with_metrics(str(params.get("uri") or ""), role=role, tenant_id=tenant_id)
    elif method == "prompts/list":
        result = mcp_2026.attach_cache_hints({"prompts": mcp_prompts.list_prompts()}, method)
    elif method == "prompts/get":
        result = _get_prompt_with_metrics(str(params.get("name") or ""), params.get("arguments") or {})
    else:
        raise HTTPException(status_code=400, detail=f"Unsupported MCP method '{method}'")
    return {"jsonrpc": "2.0", "id": req_id, "result": result}
