"""Phase 41 HITL v2 handlers for MCP Meta-Broker registry mutations and write calls."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from fastapi import HTTPException

from services.audit_service.ledger_signer import AuditLedgerSigner
from services.mcp_server_service import mcp_broker_guard as g
from shared import schemas_phase41_mcp_broker as s

EXECUTED_PHASE41_ACTIONS: list[dict[str, Any]] = []
_PHASE41_LEDGER_SIGNER = AuditLedgerSigner()
_WRITE_ROLES: frozenset[str] = frozenset({"operator", "developer", "admin"})
_FORBIDDEN_SECRET_KEYS: frozenset[str] = frozenset({"api_key", "apikey", "secret", "client_secret", "password", "access_token", "bearer_token", "auth_token", "raw_token", "token"})


def get_phase41_ledger_signer() -> AuditLedgerSigner:
    """Return the AuditLedgerSigner used to sign Phase 41 MCP Broker HITL receipts."""
    return _PHASE41_LEDGER_SIGNER


def _norm_role(payload: dict[str, Any]) -> str:
    return str(payload.get("role") or payload.get("user_role") or payload.get("requested_by_role") or "viewer").strip().lower()

def _tenant_id(payload: dict[str, Any]) -> str:
    return str(payload.get("tenant_id") or "default").strip() or "default"

def _require_preview(payload: dict[str, Any], action_type: str) -> str:
    preview = payload.get("dry_run_preview")
    if not preview or (isinstance(preview, str) and not preview.strip()):
        raise HTTPException(status_code=400, detail=f"{action_type} requires dry_run_preview.")
    return preview.strip() if isinstance(preview, str) else str(preview.get("summary_line") or preview)

def _check_no_plaintext_secrets(payload: dict[str, Any]) -> None:
    for key in _FORBIDDEN_SECRET_KEYS:
        if key in payload and payload[key] not in (None, ""):
            raise HTTPException(status_code=403, detail=f"{s.MCP_UPSTREAM_DENIED}: plaintext secret field '{key}' is forbidden; use vault_secret_ref.")

def _resolve_write_risk(payload: dict[str, Any]) -> tuple[str, int]:
    return ("CRITICAL", 600) if str(payload.get("risk_level") or "HIGH").strip().upper() == "CRITICAL" else ("HIGH", 900)

def _sanitize_value(server_id: str, value: Any, masked: list[str]) -> Any:
    if isinstance(value, str):
        clean, found = g.sanitize_upstream_text(server_id, value, wrap=False)
        masked.extend(tag for tag in found if tag not in masked)
        return clean
    if isinstance(value, dict):
        return {str(k): _sanitize_value(server_id, v, masked) for k, v in value.items()}
    return [_sanitize_value(server_id, item, masked) for item in value] if isinstance(value, list) else value

def _apply_registry_mutation(action_type: str, tid: str, server_id: str, payload: dict[str, Any], *, dry_run: bool) -> tuple[bool, str]:
    if dry_run or not bool(payload.get("apply_registry", False)):
        return False, "dry_run"
    try:
        from services.mcp_server_service import tools_mcp_broker as broker
        reg = broker.get_broker_registry()
    except (ImportError, AttributeError):
        return False, "registry_unavailable"
    if action_type == s.MCP_BROKER_REGISTER_ACTION:
        rec = s.UpstreamServerRecord(server_id=server_id, tenant_id=tid, endpoint_url=str(payload["endpoint_url"]), vault_secret_ref=str(payload["vault_secret_ref"]), description=str(payload.get("description") or ""), read_only_allowlist=list(payload.get("read_only_allowlist") or []), timeout_seconds=min(int(payload.get("timeout_seconds") or s.MAX_TIMEOUT_SECONDS), s.MAX_TIMEOUT_SECONDS))
        reg.upsert_server(rec)
    else:
        reg.remove_server(tid, server_id)
    return True, "registry_updated"

def _sign_and_record(action_type: str, tid: str, risk: str, ttl: int, mode: str, executed: bool, receipt_fields: dict[str, Any], extra: dict[str, Any]) -> dict[str, Any]:
    ref_id = f"p41_{uuid4().hex[:10]}"
    receipt = _PHASE41_LEDGER_SIGNER.append_receipt(tid, ref_id, {"action_id": ref_id, "action_type": action_type, "risk_level": risk, "tenant_id": tid, **receipt_fields})
    entry: dict[str, Any] = {"mode": mode, "action_type": action_type, "execution_ref": ref_id, "tenant_id": tid, **extra, "risk_level": risk, "allow_auto_approve": False, "ttl_seconds": ttl, "executed_write": executed, "ledger_sign_required": True, "ledger_signature": receipt.jws_signature, "ledger_receipt": receipt.model_dump(mode="json"), "executed_at": datetime.now(UTC).isoformat()}
    EXECUTED_PHASE41_ACTIONS.append(entry)
    return entry


def build_phase41_dry_run_preview(action_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Generate mandatory sanitized dry-run preview for Phase 41 MCP Broker HITL actions."""
    tid, raw_sid = _tenant_id(payload), str(payload.get("server_id") or "").strip()
    if action_type == s.MCP_BROKER_REGISTER_ACTION:
        url, transport, ref = str(payload.get("endpoint_url") or "").strip(), str(payload.get("transport") or "streamable_http"), str(payload.get("vault_secret_ref") or "").strip()
        try:
            _check_no_plaintext_secrets(payload)
            sid, safe_url, safe_ref, allowed, reason = s.validate_server_id(raw_sid), g.validate_upstream_endpoint(url, transport), s.validate_vault_secret_ref(ref), True, "ok"
        except (s.McpBrokerError, HTTPException) as exc:
            sid, safe_url, safe_ref, allowed, reason = raw_sid, url, "", False, str(getattr(exc, "detail", exc))
        return {"kind": "phase41_mcp_broker_register_server", "action_type": action_type, "tenant_id": tid, "server_id": sid, "endpoint_url": safe_url, "vault_secret_ref": safe_ref, "guard_allowed": allowed, "guard_reason": reason, "risk_level": "CRITICAL", "allow_auto_approve": False, "ttl_seconds": 600, "executed_write": False, "ledger_sign_required": True, "summary_line": f"[MCP Register CRITICAL] tenant='{tid}' server='{sid}' url='{safe_url}' (ttl=600s, allow_auto_approve=False)"}
    if action_type == s.MCP_BROKER_REMOVE_ACTION:
        try:
            sid, allowed, reason = s.validate_server_id(raw_sid), True, "ok"
        except s.McpBrokerError as exc:
            sid, allowed, reason = raw_sid, False, str(exc)
        return {"kind": "phase41_mcp_broker_remove_server", "action_type": action_type, "tenant_id": tid, "server_id": sid, "guard_allowed": allowed, "guard_reason": reason, "risk_level": "HIGH", "allow_auto_approve": False, "ttl_seconds": 600, "executed_write": False, "ledger_sign_required": True, "summary_line": f"[MCP Remove HIGH] tenant='{tid}' server='{sid}' (ttl=600s, allow_auto_approve=False)"}
    tool_name, (risk, ttl), masked = str(payload.get("tool_name") or "").strip(), _resolve_write_risk(payload), []
    try:
        sid = s.validate_server_id(raw_sid)
        sanitized_args, allowed, reason = _sanitize_value(sid, payload.get("arguments") or {}, masked), bool(tool_name), ("ok" if tool_name else "missing_tool_name")
    except s.McpBrokerError as exc:
        sid, sanitized_args, allowed, reason = raw_sid, {}, False, str(exc)
    return {"kind": "phase41_mcp_broker_invoke_write", "action_type": action_type, "tenant_id": tid, "server_id": sid, "tool_name": tool_name, "sanitized_arguments": sanitized_args, "masked_entities": masked, "guard_allowed": allowed, "guard_reason": reason, "risk_level": risk, "allow_auto_approve": False, "ttl_seconds": ttl, "executed_write": False, "ledger_sign_required": True, "summary_line": f"[MCP Write {risk}] tenant='{tid}' server='{sid}' tool='{tool_name}' (ttl={ttl}s, allow_auto_approve=False)"}


def execute_mcp_broker_register_server(payload: dict[str, Any]) -> dict[str, Any]:
    """Execute admin-only CRITICAL upstream MCP server registration with signed audit receipt."""
    if _norm_role(payload) != "admin":
        raise HTTPException(status_code=403, detail=f"{s.FORBIDDEN}: mcp_broker_register_server requires 'admin' role.")
    preview = _require_preview(payload, s.MCP_BROKER_REGISTER_ACTION)
    _check_no_plaintext_secrets(payload)
    try:
        sid, safe_url, safe_ref = s.validate_server_id(str(payload.get("server_id") or "")), g.validate_upstream_endpoint(str(payload.get("endpoint_url") or ""), str(payload.get("transport") or "streamable_http")), s.validate_vault_secret_ref(str(payload.get("vault_secret_ref") or ""))
    except s.McpBrokerError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    tid, dry_run = _tenant_id(payload), bool(payload.get("dry_run", True))
    executed, mode = _apply_registry_mutation(s.MCP_BROKER_REGISTER_ACTION, tid, sid, {**payload, "endpoint_url": safe_url, "vault_secret_ref": safe_ref}, dry_run=dry_run)
    fields = {"server_id": sid, "endpoint_url": safe_url, "vault_secret_ref": safe_ref}
    return _sign_and_record(s.MCP_BROKER_REGISTER_ACTION, tid, "CRITICAL", 600, mode, executed, {**fields, "dry_run_preview": preview}, fields)


def execute_mcp_broker_remove_server(payload: dict[str, Any]) -> dict[str, Any]:
    """Execute admin-only HIGH upstream MCP server removal with signed audit receipt."""
    if _norm_role(payload) != "admin":
        raise HTTPException(status_code=403, detail=f"{s.FORBIDDEN}: mcp_broker_remove_server requires 'admin' role.")
    preview = _require_preview(payload, s.MCP_BROKER_REMOVE_ACTION)
    try:
        sid = s.validate_server_id(str(payload.get("server_id") or ""))
    except s.McpBrokerError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    tid, dry_run = _tenant_id(payload), bool(payload.get("dry_run", True))
    executed, mode = _apply_registry_mutation(s.MCP_BROKER_REMOVE_ACTION, tid, sid, payload, dry_run=dry_run)
    return _sign_and_record(s.MCP_BROKER_REMOVE_ACTION, tid, "HIGH", 600, mode, executed, {"server_id": sid, "dry_run_preview": preview}, {"server_id": sid})


def execute_mcp_broker_invoke_write(payload: dict[str, Any]) -> dict[str, Any]:
    """Execute HIGH (operator+) or CRITICAL (admin) upstream MCP write call with redacted args."""
    role, (risk, ttl) = _norm_role(payload), _resolve_write_risk(payload)
    if role not in _WRITE_ROLES or (risk == "CRITICAL" and role != "admin"):
        req = "admin" if risk == "CRITICAL" else "operator or admin"
        raise HTTPException(status_code=403, detail=f"{s.FORBIDDEN}: {risk} mcp_broker_invoke_write requires {req} role.")
    preview = _require_preview(payload, s.MCP_BROKER_INVOKE_WRITE_ACTION)
    if not (tool_name := str(payload.get("tool_name") or "").strip()):
        raise HTTPException(status_code=400, detail="tool_name is required for mcp_broker_invoke_write.")
    try:
        sid = s.validate_server_id(str(payload.get("server_id") or ""))
    except s.McpBrokerError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    tid, masked = _tenant_id(payload), []
    safe_args = _sanitize_value(sid, payload.get("arguments") or {}, masked)
    executed = not bool(payload.get("dry_run", True)) and bool(payload.get("execute_live", False))
    fields = {"server_id": sid, "tool_name": tool_name, "sanitized_arguments": safe_args, "masked_entities": masked}
    return _sign_and_record(s.MCP_BROKER_INVOKE_WRITE_ACTION, tid, risk, ttl, "live_approved" if executed else "dry_run", executed, {**fields, "dry_run_preview": preview}, fields)


PHASE41_HANDLERS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {s.MCP_BROKER_REGISTER_ACTION: execute_mcp_broker_register_server, s.MCP_BROKER_REMOVE_ACTION: execute_mcp_broker_remove_server, s.MCP_BROKER_INVOKE_WRITE_ACTION: execute_mcp_broker_invoke_write}
__all__ = ["EXECUTED_PHASE41_ACTIONS", "PHASE41_HANDLERS", "build_phase41_dry_run_preview", "execute_mcp_broker_invoke_write", "execute_mcp_broker_register_server", "execute_mcp_broker_remove_server", "get_phase41_ledger_signer"]
