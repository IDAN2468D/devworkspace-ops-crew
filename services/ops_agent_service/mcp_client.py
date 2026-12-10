from __future__ import annotations

import asyncio
import contextvars
import itertools
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

import httpx

from services.mcp_server_service.mcp_firewall import MCPFirewall
from services.ops_agent_service.config import get_ops_settings
from shared.observability import CORRELATION_ID_HEADER, get_correlation_id
from shared.tracing import TRACEPARENT_HEADER, inject_trace_headers

MCP_ORIGIN_HEADER = "X-MCP-Origin"
MCP_CALLER_HEADER = "X-MCP-Caller"
MCP_SERVER_ORIGIN = "mcp-server-service"
OPS_AGENT_CALLER = "ops-agent"

mcp_origin_ctx: ContextVar[str] = ContextVar("mcp_origin", default="")
mcp_tenant_ctx: ContextVar[str] = ContextVar("mcp_tenant_id", default="")
mcp_auth_ctx: ContextVar[str] = ContextVar("mcp_authorization", default="")


class MCPRecursionError(RuntimeError):
    """Raised when ops-agent attempts to invoke invoke_ops_crew recursively."""


def is_mcp_recursion_origin() -> bool:
    """Return True if the current request originated from mcp-server-service."""
    return mcp_origin_ctx.get().strip().lower() == MCP_SERVER_ORIGIN


@contextmanager
def mcp_request_context(
    *,
    origin: str = "",
    tenant_id: str = "",
    authorization: str = "",
) -> Iterator[None]:
    """Propagate MCP origin, tenant, and auth headers across tool calls."""
    tok_origin = mcp_origin_ctx.set(origin.strip())
    tok_tenant = mcp_tenant_ctx.set(tenant_id.strip())
    tok_auth = mcp_auth_ctx.set(authorization.strip())
    try:
        yield
    finally:
        mcp_auth_ctx.reset(tok_auth)
        mcp_tenant_ctx.reset(tok_tenant)
        mcp_origin_ctx.reset(tok_origin)


class UnifiedMCPClient:
    """Lean JSON-RPC 2.0 client for routing ops-agent calls through mcp-server-service."""

    _id_counter = itertools.count(1)

    def __init__(
        self,
        base_url: str | None = None,
        timeout: float = 10.0,
        transport: httpx.AsyncBaseTransport | None = None,
        firewall: MCPFirewall | None = None,
    ) -> None:
        settings = get_ops_settings()
        resolved = base_url or settings.custom_mcp_url or settings.mcp_server_service_url
        self.base_url = resolved.rstrip("/")
        self.timeout = timeout
        self._transport = transport
        self.firewall = firewall or MCPFirewall()

    def _build_headers(
        self,
        *,
        tenant_id: str | None = None,
        correlation_id: str | None = None,
        authorization: str | None = None,
        traceparent: str | None = None,
    ) -> dict[str, str]:
        headers: dict[str, str] = {
            MCP_CALLER_HEADER: OPS_AGENT_CALLER,
            "X-Tenant-ID": (tenant_id or mcp_tenant_ctx.get() or "default"),
        }
        corr = correlation_id or get_correlation_id()
        if corr:
            headers[CORRELATION_ID_HEADER] = corr
        auth = authorization or mcp_auth_ctx.get()
        if auth:
            headers["Authorization"] = auth
        origin = mcp_origin_ctx.get()
        if origin:
            headers[MCP_ORIGIN_HEADER] = origin
        if traceparent:
            headers[TRACEPARENT_HEADER] = traceparent
        return inject_trace_headers(headers)

    async def rpc(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        tenant_id: str | None = None,
        correlation_id: str | None = None,
        authorization: str | None = None,
        traceparent: str | None = None,
    ) -> Any:
        if method == "tools/call" and (params or {}).get("name") == "invoke_ops_crew":
            if is_mcp_recursion_origin():
                raise MCPRecursionError(
                    "Recursive call to 'invoke_ops_crew' blocked (X-MCP-Origin: mcp-server-service)"
                )
        headers = self._build_headers(
            tenant_id=tenant_id,
            correlation_id=correlation_id,
            authorization=authorization,
            traceparent=traceparent,
        )
        payload: dict[str, Any] = {
            "jsonrpc": "2.0",
            "id": next(self._id_counter),
            "method": method,
            "params": params or {},
        }
        if tp := headers.get(TRACEPARENT_HEADER):
            payload["meta"] = {TRACEPARENT_HEADER: tp}
        async with httpx.AsyncClient(timeout=self.timeout, transport=self._transport) as client:
            resp = await client.post(f"{self.base_url}/mcp", json=payload, headers=headers)
            resp.raise_for_status()
            body = resp.json()
        if "error" in body:
            raise RuntimeError(f"MCP JSON-RPC error: {body['error']}")
        result = body.get("result")
        if method == "tools/list" and isinstance(result, dict) and isinstance(result.get("tools"), list):
            decisions = self.firewall.verify_tools_list(self.base_url, result["tools"])
            allowed_tools = [t for t, d in zip(result["tools"], decisions, strict=False) if d.allowed]
            result = {**result, "tools": allowed_tools, "firewall_blocked": len(result["tools"]) - len(allowed_tools)}
        return result

    async def call_tool(
        self,
        name: str,
        arguments: dict[str, Any] | None = None,
        *,
        tenant_id: str | None = None,
        correlation_id: str | None = None,
        authorization: str | None = None,
        traceparent: str | None = None,
    ) -> Any:
        result = await self.rpc(
            "tools/call",
            {"name": name, "arguments": arguments or {}},
            tenant_id=tenant_id,
            correlation_id=correlation_id,
            authorization=authorization,
            traceparent=traceparent,
        )
        if isinstance(result, dict) and "content" in result:
            return result["content"]
        return result

    def call_tool_sync(
        self,
        name: str,
        arguments: dict[str, Any] | None = None,
        *,
        tenant_id: str | None = None,
        correlation_id: str | None = None,
        authorization: str | None = None,
        traceparent: str | None = None,
    ) -> Any:
        coro = self.call_tool(
            name,
            arguments,
            tenant_id=tenant_id,
            correlation_id=correlation_id,
            authorization=authorization,
            traceparent=traceparent,
        )
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(coro)
        ctx = contextvars.copy_context()
        with ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(ctx.run, asyncio.run, coro).result()
