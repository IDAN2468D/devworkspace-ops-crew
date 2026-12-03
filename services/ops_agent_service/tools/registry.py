import json
import logging
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

import httpx
from pydantic import BaseModel

from services.ops_agent_service.config import get_ops_settings
from services.ops_agent_service.mcp_client import UnifiedMCPClient
from shared.rbac import check_tool_rbac

logger = logging.getLogger(__name__)
settings = get_ops_settings()


class ToolAccessError(PermissionError):
    """Raised when tool-level RBAC or trigger_source policy blocks execution."""


_auto_approve_var: ContextVar[bool] = ContextVar("_auto_approve_var", default=False)
_decision_note_var: ContextVar[str | None] = ContextVar("_decision_note_var", default=None)
_executed_collector_var: ContextVar[list[dict[str, Any]] | None] = ContextVar(
    "_executed_collector_var", default=None,
)
_user_role_var: ContextVar[str] = ContextVar("_user_role_var", default="developer")
_trigger_source_var: ContextVar[str] = ContextVar("_trigger_source_var", default="user")
_hitl_approved_var: ContextVar[bool] = ContextVar("_hitl_approved_var", default=False)

_thread_fallback_lock = threading.Lock()
_active_auto_approve_stack: list[tuple[str | None, list[dict[str, Any]]]] = []


def _get_unified_mcp_client() -> UnifiedMCPClient:
    pkg = sys.modules.get("services.ops_agent_service.tools")
    override = getattr(pkg, "_unified_mcp_client", None) if pkg is not None else None
    if override is not None:
        return override
    return UnifiedMCPClient(base_url=settings.custom_mcp_url or settings.mcp_server_service_url)


@contextmanager
def tool_execution_context(
    *,
    user_role: str = "developer",
    trigger_source: str = "user",
    hitl_approved: bool = False,
) -> Iterator[None]:
    """Bind user_role, trigger_source, and HITL approval state for tool RBAC checks."""
    tok_role = _user_role_var.set(user_role)
    tok_src = _trigger_source_var.set(trigger_source)
    tok_hitl = _hitl_approved_var.set(hitl_approved)
    try:
        yield
    finally:
        _hitl_approved_var.reset(tok_hitl)
        _trigger_source_var.reset(tok_src)
        _user_role_var.reset(tok_role)


def enforce_tool_rbac(tool_name: str, *, hitl_approved: bool | None = None) -> None:
    """Verify current user_role and trigger_source are permitted to invoke tool_name."""
    role = _user_role_var.get()
    trigger = _trigger_source_var.get()
    approved = _hitl_approved_var.get() if hitl_approved is None else hitl_approved
    allowed, reason = check_tool_rbac(
        role, tool_name, trigger_source=trigger, hitl_approved=approved,
    )
    if not allowed:
        raise ToolAccessError(f"Tool '{tool_name}' denied by RBAC ({reason}).")


def validate_tool_args[T: BaseModel](schema_cls: type[T], **kwargs: Any) -> T:
    """Strictly validate tool arguments via Pydantic before MCP or HTTP dispatch."""
    return schema_cls(**kwargs)


@contextmanager
def hitl_execution_scope(
    auto_approve: bool = False,
    decision_note: str | None = None,
) -> Iterator[list[dict[str, Any]]]:
    """Scope HITL auto-execution and collect executed actions across async tasks and worker threads."""
    collector: list[dict[str, Any]] = []
    tok_auto = _auto_approve_var.set(auto_approve)
    tok_note = _decision_note_var.set(decision_note)
    tok_coll = _executed_collector_var.set(collector)
    if auto_approve:
        with _thread_fallback_lock:
            _active_auto_approve_stack.append((decision_note, collector))
    try:
        yield collector
    finally:
        if auto_approve:
            with _thread_fallback_lock:
                if _active_auto_approve_stack:
                    _active_auto_approve_stack.pop()
        _executed_collector_var.reset(tok_coll)
        _decision_note_var.reset(tok_note)
        _auto_approve_var.reset(tok_auto)


def _current_auto_approve_context() -> tuple[bool, str | None, list[dict[str, Any]] | None]:
    if _auto_approve_var.get():
        return True, _decision_note_var.get(), _executed_collector_var.get()
    with _thread_fallback_lock:
        if _active_auto_approve_stack:
            note, collector = _active_auto_approve_stack[-1]
            return True, note, collector
    return False, None, None


def _enqueue_hitl(agent_name: str, action_type: str, summary: str, payload: dict[str, Any]) -> str:
    auto_approve, decision_note, collector = _current_auto_approve_context()
    req_body: dict[str, Any] = {
        "agent_name": agent_name,
        "action_type": action_type,
        "summary": summary,
        "payload": payload,
    }
    if auto_approve:
        req_body["auto_approve"] = True
        if decision_note:
            req_body["decision_note"] = decision_note

    resp = httpx.post(
        f"{settings.hitl_service_url}/api/v1/hitl/enqueue",
        json=req_body,
        timeout=20.0 if auto_approve else 10.0,
    )
    policy_blocked = False
    if auto_approve and resp.status_code == 403:
        policy_blocked = True
        fallback_body: dict[str, Any] = {
            "agent_name": agent_name,
            "action_type": action_type,
            "summary": summary,
            "payload": payload,
        }
        resp = httpx.post(
            f"{settings.hitl_service_url}/api/v1/hitl/enqueue",
            json=fallback_body,
            timeout=10.0,
        )
    resp.raise_for_status()
    data = resp.json()
    action_id = data["action_id"]
    if auto_approve and not policy_blocked and data.get("status") == "executed":
        if collector is not None:
            collector.append(data)
        exec_res = json.dumps(data.get("execution_result") or {}, ensure_ascii=False)
        return (
            f"Auto-executed immediately via hitl-service "
            f"(action_id={action_id}, status=executed, result={exec_res})."
        )
    if policy_blocked:
        return (
            f"Auto-approve is blocked by policy for high-risk action '{action_type}'; "
            f"queued for HITL approval via hitl-service (action_id={action_id})."
        )
    return f"Queued for HITL approval via hitl-service (action_id={action_id})."
