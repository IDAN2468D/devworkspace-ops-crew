from typing import Any
from uuid import uuid4

import httpx

from services.mcp_server_service.config import get_mcp_server_settings

settings = get_mcp_server_settings()


async def search_workspace_hybrid(query: str, top_k: int = 5) -> dict[str, Any]:
    """Run Hybrid RRF search across Elasticsearch + ChromaDB via search-service."""
    url = f"{settings.search_service_url.rstrip('/')}/api/v1/search/hybrid"
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.get(url, params={"q": query, "top_k": max(1, min(top_k, 20))})
        resp.raise_for_status()
        return resp.json()


async def enqueue_hitl_action(
    action_type: str,
    payload: dict[str, Any],
    reason: str,
    agent_name: str = "ExternalMCPClient",
) -> dict[str, Any]:
    """Enqueue a state-changing action into hitl-service for human approval."""
    url = f"{settings.hitl_service_url.rstrip('/')}/api/v1/hitl/enqueue"
    body = {"agent_name": agent_name, "action_type": action_type, "summary": reason, "payload": payload}
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(url, json=body)
        resp.raise_for_status()
        return resp.json()


async def manage_scheduled_job(
    operation: str,
    cron: str | None = None,
    task_prompt: str | None = None,
    job_id: str | None = None,
) -> dict[str, Any]:
    """List, create, trigger, or delete scheduled jobs in scheduler-service."""
    base = settings.scheduler_service_url.rstrip("/")
    op = operation.strip().lower()
    async with httpx.AsyncClient(timeout=30.0) as client:
        if op == "list":
            resp = await client.get(f"{base}/api/v1/scheduler/jobs")
            resp.raise_for_status()
            return {"jobs": resp.json()}
        if op == "create":
            payload = {
                "job_id": job_id or f"mcp_{uuid4().hex[:8]}",
                "name": (task_prompt or "MCP Scheduled Task")[:60],
                "job_type": "ops_run",
                "interval_minutes": 60,
                "cron_expression": cron,
                "enabled": True,
                "payload": {"prompt": task_prompt or "הכן בריף בוקר"},
            }
            resp = await client.post(f"{base}/api/v1/scheduler/jobs", json=payload)
            resp.raise_for_status()
            return resp.json()
        if op == "trigger" and job_id:
            resp = await client.post(f"{base}/api/v1/scheduler/jobs/{job_id}/trigger")
            resp.raise_for_status()
            return resp.json()
        if op == "delete" and job_id:
            resp = await client.delete(f"{base}/api/v1/scheduler/jobs/{job_id}")
            resp.raise_for_status()
            return resp.json()
    raise ValueError("Unsupported operation; expected 'list', 'create', 'trigger', or 'delete'")


async def invoke_ops_crew(
    prompt: str,
    session_id: str = "mcp-session",
    fast_mode: bool = False,
    tenant_id: str = "default",
) -> dict[str, Any]:
    """Invoke ops-agent-service with X-MCP-Origin recursion guard and tenant propagation."""
    if not prompt or not prompt.strip():
        raise ValueError("prompt cannot be empty")
    url = f"{settings.ops_agent_service_url.rstrip('/')}/api/v1/ops/run"
    headers = {"X-MCP-Origin": "mcp-server-service", "X-Tenant-ID": tenant_id}
    body = {"prompt": prompt.strip(), "session_id": session_id, "fast_mode": fast_mode, "source": "mcp"}
    async with httpx.AsyncClient(timeout=60.0) as client:
        resp = await client.post(url, json=body, headers=headers)
        resp.raise_for_status()
        return resp.json()


async def hitl_manage_action(
    action_id: str,
    operation: str,
    note: str | None = None,
    updated_payload: dict[str, Any] | None = None,
    tenant_id: str = "default",
    caller_role: str | None = None,
) -> dict[str, Any]:
    """Approve, reject, edit, or undo a HITL v2 action (undo requires admin role)."""
    if not action_id or not action_id.strip():
        raise ValueError("action_id cannot be empty")
    op = operation.strip().lower()
    if op not in {"approve", "reject", "edit", "undo"}:
        raise ValueError("Unsupported operation; expected 'approve', 'reject', 'edit', or 'undo'")
    if caller_role is not None:
        role = caller_role.strip().lower()
        if role == "viewer":
            raise PermissionError("Role 'viewer' is forbidden from 'hitl_manage_action'")
        if op == "undo" and role != "admin":
            raise PermissionError("Operation 'undo' on 'hitl_manage_action' requires 'admin' role")

    base = settings.hitl_service_url.rstrip("/")
    headers = {"X-Tenant-ID": tenant_id}
    async with httpx.AsyncClient(timeout=15.0) as client:
        if op in {"approve", "reject"}:
            resp = await client.post(f"{base}/api/v1/hitl/{action_id}/decide", json={"approve": op == "approve", "note": note}, headers=headers)
        elif op == "edit":
            resp = await client.patch(f"{base}/api/v1/hitl/{action_id}", json={"payload": updated_payload, "reason": note}, headers=headers)
        else:
            resp = await client.post(f"{base}/api/v1/hitl/{action_id}/undo", json={"reason": note}, headers=headers)
        resp.raise_for_status()
        return resp.json()


async def search_dlq_events(query: str = "*", limit: int = 10) -> dict[str, Any]:
    """Search failed Dead-Letter Queue (ops.dlq) events via search-service."""
    url = f"{settings.search_service_url.rstrip('/')}/api/v1/search/events"
    params = {"topic": "ops.dlq", "q": (query or "*").strip() or "*", "size": max(1, min(limit, 50))}
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.get(url, params=params)
        resp.raise_for_status()
        return resp.json()


async def read_specs_list_resource() -> dict[str, Any]:
    """Return indexed SPEC documents for MCP resource workspace://specs/list."""
    url = f"{settings.search_service_url.rstrip('/')}/api/v1/search/specs"
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(url, params={"q": "SPEC", "size": 20})
            resp.raise_for_status()
            return {"uri": "workspace://specs/list", "data": resp.json()}
    except Exception as exc:
        return {"uri": "workspace://specs/list", "data": {"hits": []}, "warning": str(exc)}


async def read_hitl_pending_resource() -> dict[str, Any]:
    """Return pending HITL approvals for MCP resource workspace://hitl/pending."""
    url = f"{settings.hitl_service_url.rstrip('/')}/api/v1/hitl/pending"
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            return {"uri": "workspace://hitl/pending", "data": resp.json()}
    except Exception as exc:
        return {"uri": "workspace://hitl/pending", "data": [], "warning": str(exc)}


async def read_metrics_summary_resource() -> dict[str, Any]:
    """Return audit & metrics summary for MCP resource workspace://metrics/summary."""
    url = f"{settings.search_service_url.rstrip('/')}/api/v1/search/reports/summary"
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            return {"uri": "workspace://metrics/summary", "data": resp.json()}
    except Exception as exc:
        return {"uri": "workspace://metrics/summary", "data": {}, "warning": str(exc)}
