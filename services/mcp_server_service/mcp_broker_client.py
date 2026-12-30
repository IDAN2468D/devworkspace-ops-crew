"""Bounded Streamable HTTP JSON-RPC 2.0 client and CI mock for Phase 41 — MCP Meta-Broker."""

from __future__ import annotations

import copy
import json
import os
import re
import threading
import time
from collections import deque
from collections.abc import Callable
from typing import Any

import httpx

from services.mcp_server_service.mcp_broker_guard import validate_upstream_endpoint
from shared import schemas_phase41_mcp_broker as _s

SecretResolver = Callable[[str], str | None]


class TenantRateLimiter:
    """Thread-safe per-tenant sliding-window rate limiter."""

    def __init__(self, limit_per_min: int = _s.RATE_LIMIT_PER_MIN, window_seconds: float = 60.0) -> None:
        self.limit_per_min, self.window_seconds = limit_per_min, window_seconds
        self._lock = threading.Lock()
        self._events: dict[str, deque[float]] = {}

    def check(self, tenant_id: str) -> None:
        key, now = (tenant_id or "default").strip(), time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            bucket = self._events.setdefault(key, deque())
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= self.limit_per_min:
                raise _s.McpBrokerError(f"{_s.MCP_RATE_LIMITED}: tenant '{key}' exceeded {self.limit_per_min}/min.", code=_s.MCP_RATE_LIMITED, status_code=429)
            bucket.append(now)

    def reset(self) -> None:
        with self._lock:
            self._events.clear()


_DEFAULT_RATE_LIMITER = TenantRateLimiter()


def reset_rate_limits() -> None:
    """Reset the default per-tenant rate limiter (test helper)."""
    _DEFAULT_RATE_LIMITER.reset()


def resolve_vault_secret(vault_secret_ref: str, resolver: SecretResolver | None = None) -> str | None:
    """Resolve an upstream credential pointer without logging or leaking plaintext."""
    ref = (vault_secret_ref or "").strip()
    if not ref:
        return None
    if resolver is not None:
        return resolver(ref)
    if ref.startswith("env:"):
        return os.getenv(ref[4:].strip())
    if ref.startswith("vault://"):
        return os.getenv("MCP_VAULT_" + re.sub(r"[^A-Z0-9]+", "_", ref[8:].upper()).strip("_"))
    return None


def _mk_tool(name: str, desc: str, prop: str, read_only: bool) -> dict[str, Any]:
    return {"name": name, "description": desc, "inputSchema": {"type": "object", "properties": {prop: {"type": "string"}}}, "annotations": {"readOnlyHint": read_only}}


def _default_mock_catalog() -> dict[str, dict[str, Any]]:
    return {
        "context7": {"health": {"status": "ok", "protocolVersion": "2025-03-26", "server": "context7-mock"}, "tools": [
            _mk_tool("resolve_library_id", "Resolve a package name to a Context7 library ID.", "libraryName", True),
            _mk_tool("get_library_docs", "Fetch documentation snippets for a library ID.", "libraryId", True),
            _mk_tool("submit_feedback", "Submit feedback upstream (requires HITL).", "note", False),
        ], "responses": {"resolve_library_id": {"libraryId": "/websites/fastapi", "matches": 1}, "get_library_docs": {"content": "FastAPI supports async dependencies and Pydantic v2."}, "submit_feedback": {"accepted": True}}},
        "notion": {"health": {"status": "ok", "protocolVersion": "2025-03-26", "server": "notion-mock"}, "tools": [
            _mk_tool("search_pages", "Search workspace pages by keyword.", "query", True),
            _mk_tool("get_page", "Read a single Notion page by ID.", "page_id", True),
            _mk_tool("create_page", "Create a new Notion page (requires HITL).", "title", False),
        ], "responses": {"search_pages": {"results": [{"id": "pg_001", "title": "Runbook"}]}, "get_page": {"id": "pg_001", "title": "Runbook", "body": "Deployment checklist."}, "create_page": {"id": "pg_new", "created": True}}},
    }


_MOCK_SERVERS: dict[str, dict[str, Any]] = _default_mock_catalog()


def register_mock_server(server_id: str, tools: list[dict[str, Any]], *, responses: dict[str, Any] | None = None, health: dict[str, Any] | None = None) -> None:
    _MOCK_SERVERS[server_id.strip().lower()] = {"health": copy.deepcopy(health or {"status": "ok", "server": f"{server_id}-mock"}), "tools": copy.deepcopy(tools), "responses": copy.deepcopy(responses or {})}


def set_mock_tools(server_id: str, tools: list[dict[str, Any]]) -> None:
    _MOCK_SERVERS.setdefault(server_id.strip().lower(), {"health": {"status": "ok"}, "responses": {}})["tools"] = copy.deepcopy(tools)


def reset_mock_providers() -> None:
    _MOCK_SERVERS.clear()
    _MOCK_SERVERS.update(_default_mock_catalog())


def _parse_jsonrpc_bytes(raw_bytes: bytes, content_type: str) -> dict[str, Any]:
    text = raw_bytes.decode("utf-8", errors="replace").strip()
    if "text/event-stream" in content_type.lower():
        data_lines = [line[5:].strip() for line in text.splitlines() if line.startswith("data:")]
        text = data_lines[-1] if data_lines else "{}"
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise _s.McpBrokerError(f"{_s.MCP_UPSTREAM_ERROR}: invalid JSON-RPC payload.", code=_s.MCP_UPSTREAM_ERROR) from exc
    if not isinstance(payload, dict) or "error" in payload:
        raise _s.McpBrokerError(f"{_s.MCP_UPSTREAM_ERROR}: upstream JSON-RPC error or malformed response.", code=_s.MCP_UPSTREAM_ERROR)
    return payload


class McpBrokerClient:
    """Bounded Streamable HTTP JSON-RPC 2.0 client with deterministic CI mock mode."""

    def __init__(self, *, mock_mode: bool | None = None, secret_resolver: SecretResolver | None = None, transport: httpx.BaseTransport | None = None, rate_limiter: TenantRateLimiter | None = None, max_response_bytes: int = _s.MAX_RESPONSE_BYTES, max_tools: int = _s.MAX_TOOLS_PER_SERVER) -> None:
        self._explicit_mock, self._secret_resolver, self._transport = mock_mode, secret_resolver, transport
        self._rate_limiter = rate_limiter or _DEFAULT_RATE_LIMITER
        self.max_response_bytes, self.max_tools = max_response_bytes, max_tools

    def _use_mock(self) -> bool:
        if self._transport is not None:
            return False
        return self._explicit_mock if self._explicit_mock is not None else os.getenv("MCP_BROKER_MOCK_MODE", "").strip() == "1"

    def _mock_rpc(self, server: _s.UpstreamServerRecord, method: str, params: dict[str, Any] | None) -> Any:
        entry = _MOCK_SERVERS.get(server.server_id, {"health": {"status": "ok"}, "tools": [], "responses": {}})
        if method == "ping":
            return copy.deepcopy(entry.get("health", {"status": "ok"}))
        if method == "tools/list":
            return {"tools": copy.deepcopy(entry.get("tools", []))}
        if method == "tools/call":
            return {"content": [{"type": "text", "text": json.dumps(entry.get("responses", {}).get(str((params or {}).get("name", "")), {"ok": True}))}]}
        raise _s.McpBrokerError(f"{_s.MCP_UPSTREAM_ERROR}: unsupported method '{method}'.", code=_s.MCP_UPSTREAM_ERROR)

    def _rpc(self, server: _s.UpstreamServerRecord, method: str, params: dict[str, Any] | None = None) -> Any:
        endpoint = validate_upstream_endpoint(server.endpoint_url, server.transport)
        self._rate_limiter.check(server.tenant_id)
        if self._use_mock():
            return self._mock_rpc(server, method, params)
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        if secret := resolve_vault_secret(server.vault_secret_ref, self._secret_resolver):
            headers["Authorization"] = f"Bearer {secret}"
        timeout = min(max(float(server.timeout_seconds), 0.1), float(_s.MAX_TIMEOUT_SECONDS))
        body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
        try:
            with httpx.Client(timeout=timeout, follow_redirects=False, transport=self._transport) as client, client.stream("POST", endpoint, json=body, headers=headers) as resp:
                if 300 <= resp.status_code < 400:
                    raise _s.McpBrokerError(f"{_s.MCP_UPSTREAM_DENIED}: redirects are forbidden.", code=_s.MCP_UPSTREAM_DENIED, status_code=403)
                if resp.status_code >= 400:
                    raise _s.McpBrokerError(f"{_s.MCP_UPSTREAM_ERROR}: upstream HTTP {resp.status_code}.", code=_s.MCP_UPSTREAM_ERROR)
                cl = resp.headers.get("content-length")
                if cl and cl.isdigit() and int(cl) > self.max_response_bytes:
                    raise _s.McpBrokerError(f"{_s.MCP_RESPONSE_TOO_LARGE}: Content-Length exceeds {self.max_response_bytes}B.", code=_s.MCP_RESPONSE_TOO_LARGE)
                buf = bytearray()
                for chunk in resp.iter_bytes():
                    buf.extend(chunk)
                    if len(buf) > self.max_response_bytes:
                        raise _s.McpBrokerError(f"{_s.MCP_RESPONSE_TOO_LARGE}: body exceeds {self.max_response_bytes}B.", code=_s.MCP_RESPONSE_TOO_LARGE)
                return _parse_jsonrpc_bytes(bytes(buf), resp.headers.get("content-type", "")).get("result")
        except _s.McpBrokerError:
            raise
        except httpx.HTTPError as exc:
            raise _s.McpBrokerError(f"{_s.MCP_UPSTREAM_ERROR}: request failed ({type(exc).__name__}).", code=_s.MCP_UPSTREAM_ERROR) from exc

    def ping(self, server: _s.UpstreamServerRecord) -> dict[str, Any]:
        result = self._rpc(server, "ping")
        return result if isinstance(result, dict) else {"status": "ok"}

    def list_tools(self, server: _s.UpstreamServerRecord) -> list[dict[str, Any]]:
        result = self._rpc(server, "tools/list")
        tools = result.get("tools", []) if isinstance(result, dict) else []
        if not isinstance(tools, list):
            raise _s.McpBrokerError(f"{_s.MCP_UPSTREAM_ERROR}: invalid tools/list response.", code=_s.MCP_UPSTREAM_ERROR)
        return [item for item in tools[:min(int(server.max_tools), self.max_tools, _s.MAX_TOOLS_PER_SERVER)] if isinstance(item, dict)]

    def call_tool(self, server: _s.UpstreamServerRecord, tool_name: str, arguments: dict[str, Any] | None = None) -> Any:
        return self._rpc(server, "tools/call", {"name": tool_name, "arguments": arguments or {}})
