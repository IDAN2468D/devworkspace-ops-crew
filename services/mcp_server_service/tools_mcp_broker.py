"""Phase 41 MCP Tool #87: mcp_meta_broker (Zero-Trust upstream MCP federation + HITL v2)."""

from __future__ import annotations

import json
import os
from typing import Any
from uuid import uuid4

from services.audit_service.ledger_signer import AuditLedgerSigner
from services.mcp_server_service import mcp_broker_guard as _g
from services.mcp_server_service.mcp_broker_client import McpBrokerClient
from shared import schemas_phase41_mcp_broker as _s

MCP_BROKER_READ_ACTIONS: frozenset[str] = frozenset({"list_servers", "health", "discover_tools", "invoke_read"})
MCP_BROKER_WRITE_ACTIONS: frozenset[str] = frozenset({"propose_invoke_write", "propose_register_server", "propose_remove_server"})
MCP_BROKER_ALLOWED_ACTIONS: frozenset[str] = MCP_BROKER_READ_ACTIONS | MCP_BROKER_WRITE_ACTIONS
MCP_BROKER_WRITE_ROLES: frozenset[str] = frozenset({"operator", "developer", "admin"})
MCP_BROKER_ADMIN_ROLES: frozenset[str] = frozenset({"admin"})
BROKER_HITL_PROPOSALS: list[dict[str, Any]] = []
_BROKER_LEDGER_SIGNER = AuditLedgerSigner()


def _norm_tenant(tenant_id: str | None) -> str: return (tenant_id or "default").strip() or "default"
def _builtin_tool_names() -> frozenset[str]:
    from services.mcp_server_service.tools_registry import TOOL_REGISTRY
    return frozenset(TOOL_REGISTRY.keys())
def _default_seed_records(tenant_id: str = "default") -> list[_s.UpstreamServerRecord]:
    return [
        _s.UpstreamServerRecord(server_id="context7", tenant_id=tenant_id, endpoint_url="https://mcp.context7.com/mcp", vault_secret_ref="vault://mcp/context7", description="Context7 docs MCP server", read_only_allowlist=["resolve_library_id", "get_library_docs"]),
        _s.UpstreamServerRecord(server_id="notion", tenant_id=tenant_id, endpoint_url="https://mcp.notion.com/mcp", vault_secret_ref="vault://mcp/notion", description="Notion workspace MCP server", read_only_allowlist=["search_pages", "get_page"]),
    ]


class McpBrokerRegistry:
    """Tenant-isolated in-memory registry of external Streamable HTTP MCP servers."""

    def __init__(self, *, seed_defaults: bool = False) -> None:
        self._servers: dict[tuple[str, str], _s.UpstreamServerRecord] = {}
        if seed_defaults: self.reset(seed_defaults=True)  # noqa: E701

    def list_servers(self, tenant_id: str) -> list[_s.UpstreamServerRecord]:
        tid = _norm_tenant(tenant_id)
        return [r.model_copy(deep=True) for (t, _), r in sorted(self._servers.items()) if t == tid]

    def get_server(self, tenant_id: str, server_id: str) -> _s.UpstreamServerRecord:
        tid, sid = _norm_tenant(tenant_id), _s.validate_server_id(server_id)
        if (rec := self._servers.get((tid, sid))) is None:
            raise _s.McpBrokerError(f"{_s.MCP_SERVER_NOT_FOUND}: '{sid}' not found in '{tid}'.", code=_s.MCP_SERVER_NOT_FOUND)
        return rec.model_copy(deep=True)

    def upsert_server(self, record: _s.UpstreamServerRecord) -> _s.UpstreamServerRecord:
        stored = record.model_copy(update={"tenant_id": _norm_tenant(record.tenant_id)}, deep=True)
        self._servers[(stored.tenant_id, stored.server_id)] = stored
        return stored.model_copy(deep=True)

    def remove_server(self, tenant_id: str, server_id: str) -> _s.UpstreamServerRecord:
        tid, sid = _norm_tenant(tenant_id), _s.validate_server_id(server_id)
        if (removed := self._servers.pop((tid, sid), None)) is None:
            raise _s.McpBrokerError(f"{_s.MCP_SERVER_NOT_FOUND}: '{sid}' not found in '{tid}'.", code=_s.MCP_SERVER_NOT_FOUND)
        return removed.model_copy(deep=True)

    def set_status(self, tenant_id: str, server_id: str, status: _s.ServerStatus) -> _s.UpstreamServerRecord:
        return self.upsert_server(self.get_server(tenant_id, server_id).model_copy(update={"status": status}))

    def set_pinned_hash(self, tenant_id: str, server_id: str, schema_hash: str) -> _s.UpstreamServerRecord:
        return self.upsert_server(self.get_server(tenant_id, server_id).model_copy(update={"pinned_schema_hash": schema_hash}))

    def reset(self, *, seed_defaults: bool = True) -> None:
        self._servers.clear()
        for rec in (_default_seed_records("default") if seed_defaults else ()):
            self._servers[(rec.tenant_id, rec.server_id)] = rec


_DEFAULT_REGISTRY = McpBrokerRegistry(seed_defaults=True)
def get_broker_registry() -> McpBrokerRegistry: return _DEFAULT_REGISTRY
def get_broker_ledger_signer() -> AuditLedgerSigner: return _BROKER_LEDGER_SIGNER
def reset_broker_registry(*, seed_defaults: bool = True) -> None: _DEFAULT_REGISTRY.reset(seed_defaults=seed_defaults)
def _err(status_code: int, code: str, message: str, *, action: str = "", tenant_id: str = "default", server_id: str | None = None) -> dict[str, Any]:
    return {"ok": False, "status_code": status_code, "error_code": code, "message": message, "action": action, "tenant_id": tenant_id, "server_id": server_id, "hitl_enqueued": False, "executed_write": False}


def _strip_ns(server_id: str, tool_name: str) -> str:
    clean, prefix = (tool_name or "").strip(), f"ext::{server_id}::"
    if clean.startswith(prefix): return clean[len(prefix):]  # noqa: E701
    if clean.startswith("ext::"):
        raise _s.McpBrokerError(f"{_s.MCP_TOOL_SHADOWING}: mismatched namespace '{clean}'.", code=_s.MCP_TOOL_SHADOWING)
    return clean


def _verify_or_pin(reg: McpBrokerRegistry, srv: _s.UpstreamServerRecord, raw_tools: list[dict[str, Any]]) -> str:
    try:
        digest = _g.verify_pinned_schema(srv.pinned_schema_hash, raw_tools)
    except _s.McpBrokerError as exc:
        if exc.code == _s.MCP_SCHEMA_DRIFT:
            reg.set_status(srv.tenant_id, srv.server_id, _s.ServerStatus.QUARANTINED)
        raise
    if not srv.pinned_schema_hash:
        reg.set_pinned_hash(srv.tenant_id, srv.server_id, digest)
    return digest


def _probe_health(srv: _s.UpstreamServerRecord, cli: McpBrokerClient) -> dict[str, Any]:
    if srv.status != _s.ServerStatus.ACTIVE:
        return {"server_id": srv.server_id, "status": srv.status.value, "healthy": False}
    _g.validate_upstream_endpoint(srv.endpoint_url, srv.transport)
    return {"server_id": srv.server_id, "status": srv.status.value, "healthy": True, "probe": cli.ping(srv)}


def _handle_read(act: str, tid: str, srv_id: str, tool_name: str, arguments: dict[str, Any], reg: McpBrokerRegistry, cli: McpBrokerClient) -> dict[str, Any]:
    if act == "list_servers":
        return {"ok": True, "status_code": 200, "action": act, "tenant_id": tid, "servers": [r.model_dump(mode="json") for r in reg.list_servers(tid)], "executed_write": False}
    if act == "health":
        targets = [reg.get_server(tid, srv_id)] if srv_id else reg.list_servers(tid)
        return {"ok": True, "status_code": 200, "action": act, "tenant_id": tid, "server_id": srv_id or None, "data": {"servers": [_probe_health(s, cli) for s in targets]}, "executed_write": False}
    srv = reg.get_server(tid, srv_id)
    if srv.status != _s.ServerStatus.ACTIVE:
        raise _s.McpBrokerError(f"{_s.MCP_SERVER_QUARANTINED}: server '{srv.server_id}' is {srv.status.value}.", code=_s.MCP_SERVER_QUARANTINED)
    _g.validate_upstream_endpoint(srv.endpoint_url, srv.transport)
    raw_tools, builtins = cli.list_tools(srv), _builtin_tool_names()
    for t in raw_tools: _g.check_anti_shadowing(str(t.get("name") or ""), builtins)  # noqa: E701
    digest = _verify_or_pin(reg, srv, raw_tools)
    if act == "discover_tools":
        summaries, masked = [], []
        for t in raw_tools:
            raw_name, desc_raw = str(t.get("name") or ""), str(t.get("description") or "")
            desc, m = _g.sanitize_upstream_text(srv.server_id, desc_raw, wrap=True)
            masked.extend(m); ro = _g.is_tool_read_only(t, srv.read_only_allowlist)  # noqa: E702
            summaries.append(_s.UpstreamToolSummary(namespaced_name=_s.namespaced_tool_name(srv.server_id, raw_name), raw_name=raw_name, description=desc, input_schema=t.get("inputSchema") or {}, read_only=ro, risk_level="LOW" if ro else "HIGH").model_dump())
        return {"ok": True, "status_code": 200, "action": act, "tenant_id": tid, "server_id": srv.server_id, "pinned_schema_hash": digest, "tools": summaries, "masked_entities": sorted(set(masked)), "executed_write": False}
    raw_name = _g.check_anti_shadowing(_strip_ns(srv.server_id, tool_name), builtins)
    tool_def = next((t for t in raw_tools if str(t.get("name") or "") == raw_name), None)
    if tool_def is None or not _g.is_tool_read_only(tool_def, srv.read_only_allowlist):
        raise _s.McpBrokerError(f"{_s.MCP_WRITE_REQUIRES_HITL}: '{raw_name}' requires propose_invoke_write.", code=_s.MCP_WRITE_REQUIRES_HITL)
    out = cli.call_tool(srv, raw_name, arguments)
    wrapped, masked = _g.sanitize_upstream_text(srv.server_id, out if isinstance(out, str) else json.dumps(out, ensure_ascii=False, default=str), wrap=True)
    return {"ok": True, "status_code": 200, "action": act, "tenant_id": tid, "server_id": srv.server_id, "tool_name": _s.namespaced_tool_name(srv.server_id, raw_name), "pinned_schema_hash": digest, "data": wrapped, "masked_entities": sorted(set(masked)), "executed_write": False}


def _handle_propose(act: str, tid: str, role: str, srv_id: str, tool_name: str, arguments: dict[str, Any], endpoint_url: str, transport: str, vault_secret_ref: str, description: str, read_only_allowlist: list[str] | None, risk_level: str, reason: str, reg: McpBrokerRegistry) -> dict[str, Any]:
    masked: list[str] = []
    if act == "propose_register_server":
        if role not in MCP_BROKER_ADMIN_ROLES: return _err(403, _s.FORBIDDEN, "propose_register_server requires 'admin' role.", action=act, tenant_id=tid)  # noqa: E701
        sid, safe_url, safe_ref = _s.validate_server_id(srv_id), _g.validate_upstream_endpoint(endpoint_url, transport), _s.validate_vault_secret_ref(vault_secret_ref)
        risk, ttl, approval_action, ref_id = "CRITICAL", 600, _s.MCP_BROKER_REGISTER_ACTION, f"mcpreg_{uuid4().hex[:10]}"
        preview = {"summary": f"Register upstream MCP '{sid}' in '{tid}'", "server_id": sid, "tenant_id": tid, "endpoint_url": safe_url, "transport": transport, "vault_secret_ref": safe_ref, "read_only_allowlist": list(read_only_allowlist or []), "description": description[:200], "rollback_plan": f"remove '{sid}' from '{tid}'"}
    elif act == "propose_remove_server":
        if role not in MCP_BROKER_ADMIN_ROLES: return _err(403, _s.FORBIDDEN, "propose_remove_server requires 'admin' role.", action=act, tenant_id=tid)  # noqa: E701
        srv = reg.get_server(tid, srv_id)
        sid, risk, ttl, approval_action, ref_id = srv.server_id, "HIGH", 600, _s.MCP_BROKER_REMOVE_ACTION, f"mcprm_{uuid4().hex[:10]}"
        preview = {"summary": f"Remove upstream MCP '{sid}' from '{tid}'", "server_id": sid, "tenant_id": tid, "rollback_plan": f"re-register '{sid}' via admin HITL"}
    else:
        risk = "CRITICAL" if str(risk_level or "HIGH").upper() == "CRITICAL" else "HIGH"
        if role not in (MCP_BROKER_ADMIN_ROLES if risk == "CRITICAL" else MCP_BROKER_WRITE_ROLES): return _err(403, _s.FORBIDDEN, f"propose_invoke_write ({risk}) denied for role '{role}'.", action=act, tenant_id=tid)  # noqa: E701
        srv = reg.get_server(tid, srv_id)
        if srv.status != _s.ServerStatus.ACTIVE: raise _s.McpBrokerError(f"{_s.MCP_SERVER_QUARANTINED}: server '{srv.server_id}' is {srv.status.value}.", code=_s.MCP_SERVER_QUARANTINED)  # noqa: E701
        sid, raw_name = srv.server_id, _g.check_anti_shadowing(_strip_ns(srv.server_id, tool_name), _builtin_tool_names())
        safe_args, masked = _g.sanitize_upstream_text(sid, json.dumps(arguments or {}, ensure_ascii=False, default=str), wrap=False)
        ttl, approval_action, ref_id = (600 if risk == "CRITICAL" else 900), _s.MCP_BROKER_INVOKE_WRITE_ACTION, f"mcpwr_{uuid4().hex[:10]}"
        preview = {"summary": f"Invoke write '{raw_name}' on '{sid}' ({risk})", "server_id": sid, "tenant_id": tid, "tool_name": _s.namespaced_tool_name(sid, raw_name), "sanitized_arguments": safe_args, "reason": reason[:240], "rollback_plan": f"compensate '{raw_name}' on '{sid}'"}
    receipt = _BROKER_LEDGER_SIGNER.append_receipt(tid, ref_id, {"action_id": ref_id, "action_type": approval_action, "risk_level": risk, "ttl_seconds": ttl, "allow_auto_approve": False, "tenant_id": tid, "role": role, "dry_run_preview": preview})
    proposal = {"ok": True, "status_code": 200, "status": "pending_hitl", "action": act, "proposal_id": ref_id, "tenant_id": tid, "server_id": sid, "approval_action": approval_action, "risk_level": risk, "allow_auto_approve": False, "ttl_seconds": ttl, "hitl_required": True, "hitl_enqueued": True, "executed_write": False, "dry_run_preview": preview, "masked_entities": sorted(set(masked)), "ledger_signature": receipt.jws_signature, "ledger_receipt": receipt.model_dump(mode="json")}
    BROKER_HITL_PROPOSALS.append(proposal); return proposal  # noqa: E702


def mcp_meta_broker(
    action: str = "list_servers", server_id: str = "", tool_name: str = "", arguments: dict[str, Any] | None = None,
    endpoint_url: str = "", transport: str = "streamable_http", vault_secret_ref: str = "", description: str = "",
    read_only_allowlist: list[str] | None = None, risk_level: str = "HIGH", reason: str = "",
    tenant_id: str = "default", caller_role: str = "viewer", *, mock_mode: bool | None = None,
    registry: McpBrokerRegistry | None = None, client: McpBrokerClient | None = None,
) -> dict[str, Any]:
    """MCP Tool #87: Zero-Trust upstream MCP federation broker (read-only default, HITL for writes/mutations)."""
    act, tid, role = (action or "").strip().lower(), _norm_tenant(tenant_id), (caller_role or "viewer").strip().lower()
    if act not in MCP_BROKER_ALLOWED_ACTIONS: return _err(400, "INVALID_ACTION", f"Unsupported action '{act}'.", action=act, tenant_id=tid)  # noqa: E701
    reg, cli = (registry or _DEFAULT_REGISTRY), (client or McpBrokerClient(mock_mode=mock_mode if mock_mode is not None else (os.getenv("MCP_BROKER_MOCK_MODE", "1") == "1")))
    try:
        return _handle_read(act, tid, server_id.strip(), tool_name.strip(), arguments or {}, reg, cli) if act in MCP_BROKER_READ_ACTIONS else _handle_propose(act, tid, role, server_id.strip(), tool_name.strip(), arguments or {}, endpoint_url, transport, vault_secret_ref, description, read_only_allowlist, risk_level, reason, reg)
    except _s.McpBrokerError as exc:
        return _err(exc.status_code, exc.code, str(exc), action=act, tenant_id=tid, server_id=server_id.strip() or None)
__all__ = ["BROKER_HITL_PROPOSALS", "MCP_BROKER_ADMIN_ROLES", "MCP_BROKER_ALLOWED_ACTIONS", "MCP_BROKER_READ_ACTIONS", "MCP_BROKER_WRITE_ACTIONS", "MCP_BROKER_WRITE_ROLES", "McpBrokerRegistry", "get_broker_ledger_signer", "get_broker_registry", "mcp_meta_broker", "reset_broker_registry"]
