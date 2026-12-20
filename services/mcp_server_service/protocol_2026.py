"""MCP 2026-07-28 protocol helpers: stateless core, discovery, headers, cache hints, MRTR, and MCP Apps."""

from __future__ import annotations

from collections.abc import Mapping, MutableMapping
from typing import Any

from services.mcp_server_service.elicitation_store import is_secret_field_name

PROTOCOL_VERSION_2026 = "2026-07-28"
PROTOCOL_VERSION_LEGACY = "2024-11-05"
SUPPORTED_PROTOCOL_VERSIONS = frozenset({PROTOCOL_VERSION_2026, PROTOCOL_VERSION_LEGACY})
TASKS_EXTENSION = "io.modelcontextprotocol/tasks"
APPS_EXTENSION = "io.modelcontextprotocol/apps"
SUPPORTED_MCP_APP_TYPES = frozenset({"chart", "hitl_form", "blast_radius", "table", "card"})
CACHE_HINTS_BY_METHOD: dict[str, dict[str, Any]] = {
    "tools/list": {"ttlMs": 60_000, "cacheScope": "tenant"},
    "prompts/list": {"ttlMs": 300_000, "cacheScope": "global"},
    "resources/list": {"ttlMs": 30_000, "cacheScope": "tenant"},
    "resources/templates/list": {"ttlMs": 60_000, "cacheScope": "global"},
}
HITL_CONFIRMATION_TOOLS = frozenset({"enqueue_hitl_action", "hitl_manage_action", "manage_scheduled_job"})
AUTO_INJECTED_PARAMS = frozenset({"tenant_id", "caller_role"})
MRTR_TRIGGER_KEYS = ("mrtr", "requireConfirmation", "inputResponses")


def negotiate_protocol_version(
    headers: Mapping[str, str], params: dict[str, Any] | None = None, *, default: str = PROTOCOL_VERSION_LEGACY
) -> str:
    """Resolve negotiated MCP protocol version from headers or params."""
    requested = str(headers.get("mcp-protocol-version") or "").strip() or str((params or {}).get("protocolVersion") or "").strip()
    if not requested:
        return default
    if requested in SUPPORTED_PROTOCOL_VERSIONS:
        return requested
    raise ValueError(f"Unsupported MCP-Protocol-Version '{requested}'. Supported: {sorted(SUPPORTED_PROTOCOL_VERSIONS)}")


def is_stateless_2026(headers: Mapping[str, str]) -> bool:
    """Return True when the request targets MCP 2026-07-28 stateless core."""
    return str(headers.get("mcp-protocol-version") or "").strip() == PROTOCOL_VERSION_2026


def extract_and_validate_mcp_headers(
    headers: Mapping[str, str], rpc_method: str, params: dict[str, Any]
) -> dict[str, str | None]:
    """Validate SEP-2243 Mcp-Method and Mcp-Name headers against the JSON-RPC payload."""
    hdr_method = str(headers.get("mcp-method") or "").strip()
    hdr_name = str(headers.get("mcp-name") or "").strip()
    if hdr_method and hdr_method != rpc_method:
        raise ValueError(f"Mcp-Method header '{hdr_method}' does not match JSON-RPC method '{rpc_method}'")

    expected_name: str | None = None
    if rpc_method in ("tools/call", "prompts/get"):
        expected_name = str(params.get("name") or "").strip() or None
    elif rpc_method == "resources/read":
        expected_name = str(params.get("uri") or "").strip() or None
    elif rpc_method in ("tasks/get", "tasks/update"):
        expected_name = str(params.get("taskId") or params.get("task_id") or "").strip() or None

    if hdr_name and expected_name and hdr_name != expected_name:
        raise ValueError(f"Mcp-Name header '{hdr_name}' does not match target '{expected_name}'")

    default_ver = PROTOCOL_VERSION_2026 if rpc_method == "server/discover" else PROTOCOL_VERSION_LEGACY
    protocol_version = negotiate_protocol_version(headers, params, default=default_ver)
    return {"mcp_method": hdr_method or rpc_method, "mcp_name": hdr_name or expected_name, "protocol_version": protocol_version}


def apply_response_headers(response_headers: MutableMapping[str, str], meta: Mapping[str, str | None]) -> None:
    """Echo negotiated MCP 2026 protocol & routing headers onto the HTTP response."""
    response_headers["MCP-Protocol-Version"] = str(meta["protocol_version"])
    response_headers["Mcp-Method"] = str(meta["mcp_method"])
    if meta.get("mcp_name"):
        response_headers["Mcp-Name"] = str(meta["mcp_name"])


def attach_cache_hints(result: dict[str, Any], method: str) -> dict[str, Any]:
    """Attach SEP-2549 ttlMs and cacheScope hints to list responses."""
    hints = CACHE_HINTS_BY_METHOD.get(method)
    return {**result, "ttlMs": hints["ttlMs"], "cacheScope": hints["cacheScope"]} if hints else result


def build_mcp_app_payload(
    app_type: str, title: str, data: dict[str, Any], *, actions: list[dict[str, Any]] | None = None, metadata: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Build an inline MCP Apps (io.modelcontextprotocol/apps) UI descriptor."""
    normalized = (app_type or "").strip().lower()
    if normalized not in SUPPORTED_MCP_APP_TYPES:
        raise ValueError(f"Unsupported MCP App type '{app_type}'. Supported: {sorted(SUPPORTED_MCP_APP_TYPES)}")
    return {
        "type": "mcp_app", "extension": APPS_EXTENSION, "protocolVersion": PROTOCOL_VERSION_2026,
        "appType": normalized, "title": title, "data": data, "actions": actions or [], "metadata": metadata or {},
    }


def _extensions_manifest() -> dict[str, Any]:
    return {
        TASKS_EXTENSION: {"version": PROTOCOL_VERSION_2026, "methods": ["tasks/create", "tasks/get", "tasks/update", "subscriptions/listen"]},
        APPS_EXTENSION: {"version": PROTOCOL_VERSION_2026, "uiTypes": sorted(SUPPORTED_MCP_APP_TYPES)},
    }


def build_initialize_result(service_name: str, protocol_version: str, *, version: str = "2.2.0") -> dict[str, Any]:
    """Build backward-compatible initialize response (2024-11-05 or 2026-07-28)."""
    res: dict[str, Any] = {
        "protocolVersion": protocol_version,
        "serverInfo": {"name": service_name, "version": version},
        "capabilities": {"tools": {}, "resources": {}, "prompts": {}},
    }
    if protocol_version == PROTOCOL_VERSION_2026:
        res["extensions"] = _extensions_manifest()
    return res


def build_server_discover(
    service_name: str, *, version: str = "2.2.0", tools_count: int = 0, resources_count: int = 0, prompts_count: int = 0
) -> dict[str, Any]:
    """Build the MCP 2026-07-28 server/discover capability response."""
    return {
        "protocolVersion": PROTOCOL_VERSION_2026,
        "supportedProtocolVersions": sorted(SUPPORTED_PROTOCOL_VERSIONS),
        "stateless": True,
        "serverInfo": {"name": service_name, "version": version},
        "capabilities": {
            "tools": {"listChanged": False, "count": tools_count},
            "resources": {"subscribe": True, "count": resources_count},
            "prompts": {"listChanged": False, "count": prompts_count},
            "mrtr": {"enabled": True, "sep": "SEP-2322"},
            "cacheHints": {"enabled": True, "sep": "SEP-2549"},
            "headerRouting": {"enabled": True, "headers": ["Mcp-Method", "Mcp-Name"], "sep": "SEP-2243"},
        },
        "extensions": _extensions_manifest(),
    }


def _index_input_responses(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return dict(raw)
    if isinstance(raw, list):
        return {str(item["id"]): item.get("value", item) for item in raw if isinstance(item, dict) and item.get("id")}
    return {}


def _needs_hitl_confirmation(tool_name: str, arguments: dict[str, Any], params: dict[str, Any]) -> bool:
    return (
        params.get("requireConfirmation") is True
        or tool_name in HITL_CONFIRMATION_TOOLS
        or (tool_name == "jira_query_or_create" and str(arguments.get("action") or "").lower() == "create")
    )


def evaluate_mrtr_tool_call(
    tool_name: str, arguments: dict[str, Any], tool_spec: dict[str, Any] | None, params: dict[str, Any]
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """Evaluate SEP-2322 MRTR requirements; returns (mrtr_response_or_None, resolved_arguments)."""
    resolved_args = dict(arguments)
    responses = _index_input_responses(params.get("inputResponses"))
    for key, val in responses.items():
        if key.startswith("param:"):
            resolved_args[key.split(":", 1)[1]] = val
        elif key != "hitl_confirmation" and key not in resolved_args:
            resolved_args[key] = val

    schema = (tool_spec or {}).get("inputSchema") or {}
    props = schema.get("properties") or {}
    required = [p for p in (schema.get("required") or []) if p not in AUTO_INJECTED_PARAMS]
    missing = [p for p in required if p not in resolved_args or resolved_args[p] in (None, "")]
    if missing:
        reqs = []
        for p in missing:
            if is_secret_field_name(p):
                reqs.append({"id": f"url:{p}", "kind": "url_elicitation", "mode": "url", "field": p, "required": True, "url": f"{str(params.get('elicitationBaseUrl') or 'https://auth.devworkspace.local/elicit').rstrip('/')}/{tool_name}/{p}", "prompt": f"Complete secure out-of-band authentication for '{p}'."})
            else:
                reqs.append({"id": f"param:{p}", "kind": "parameter", "mode": "form", "field": p, "schema": props.get(p, {"type": "string"}), "required": True, "prompt": f"Provide required parameter '{p}' for tool '{tool_name}'."})
        return {"resultType": "input_required", "tool": tool_name, "reason": "missing_required_parameters", "inputRequests": reqs}, resolved_args

    if _needs_hitl_confirmation(tool_name, resolved_args, params):
        confirm = responses.get("hitl_confirmation")
        approved = confirm.get("approved") if isinstance(confirm, dict) else confirm
        if approved is False:
            return {"resultType": "rejected", "tool": tool_name, "cancelled": True, "reason": "HITL confirmation rejected"}, resolved_args
        if approved is not True:
            app_ui = build_mcp_app_payload(
                "hitl_form", f"Confirm execution of {tool_name}", {"tool": tool_name, "arguments": resolved_args},
                actions=[{"id": "approve", "label": "Approve"}, {"id": "reject", "label": "Reject"}],
            )
            return {
                "resultType": "input_required", "tool": tool_name, "reason": "hitl_confirmation_required",
                "inputRequests": [{"id": "hitl_confirmation", "kind": "confirmation", "required": True, "prompt": f"Approve execution of state-changing tool '{tool_name}'?"}],
                "mcpApp": app_ui,
            }, resolved_args
    return None, resolved_args
