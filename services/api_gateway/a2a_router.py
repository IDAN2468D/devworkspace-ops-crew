"""A2A v1.0.1 Gateway Router: Agent Card (JWS), Task State Machine, HITL mapping, and SSE streaming."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse, StreamingResponse

from shared.auth_utils import DEFAULT_TENANT_ID, decode_jwt_token
from shared.events import TOPIC_A2A_TASK_UPDATED, KafkaEventBus
from shared.rbac import Role, parse_role
from shared.schemas_phase7 import A2AAgentCard, A2AStatus, A2ATaskCreateRequest, A2ATaskState

_A2A_TASKS: dict[str, A2ATaskState] = {}
_TERMINAL_STATUSES = frozenset({"completed", "failed", "canceled", "rejected"})
_CREATE_ROLES = frozenset({Role.DEVELOPER.value, Role.ADMIN.value})
_READ_ROLES = frozenset({Role.VIEWER.value, Role.DEVELOPER.value, Role.ADMIN.value})


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def sign_agent_card_jws(card_payload: dict[str, Any], secret: str) -> str:
    """Create a compact HS256 JWS signature over the canonical Agent Card payload."""
    header = _b64url(json.dumps({"alg": "HS256", "typ": "JWS"}, separators=(",", ":")).encode("utf-8"))
    body = _b64url(json.dumps(card_payload, sort_keys=True, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{header}.{body}".encode("ascii")
    sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{header}.{body}.{_b64url(sig)}"


def reset_a2a_store() -> None:
    """Clear the in-memory A2A task store (for deterministic unit tests)."""
    _A2A_TASKS.clear()


def update_a2a_task_status(
    task_id: str,
    new_status: A2AStatus,
    hitl_action_id: str | None = None,
    artifacts: list[dict[str, Any]] | None = None,
) -> A2ATaskState:
    """Update an existing A2A task state in-place and return the updated model."""
    task = _A2A_TASKS.get(task_id)
    if task is None:
        raise KeyError(f"Unknown A2A task_id: {task_id}")
    updates: dict[str, Any] = {"status": new_status, "updated_at": datetime.now(UTC)}
    if hitl_action_id is not None:
        updates["hitl_action_id"] = hitl_action_id
    if artifacts is not None:
        updates["artifacts"] = artifacts
    updated = task.model_copy(update=updates)
    _A2A_TASKS[task_id] = updated
    return updated


def _extract_a2a_identity(request: Request, settings: Any, allowed_roles: frozenset[str]) -> tuple[str, str]:
    auth_header = request.headers.get("authorization", "")
    token = auth_header[7:].strip() if auth_header.lower().startswith("bearer ") else request.cookies.get("ops_session")
    if token:
        claims = decode_jwt_token(token, settings.jwt_secret_key, settings.jwt_algorithm)
        role = parse_role(claims.get("role"), default=Role.DEVELOPER).value
        tenant_id = str(claims.get("tenant_id") or DEFAULT_TENANT_ID)
    else:
        if getattr(settings, "auth_required", False):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required for A2A tasks.")
        role = parse_role(request.headers.get("x-user-role"), default=Role.DEVELOPER).value
        tenant_id = (request.headers.get("x-tenant-id") or DEFAULT_TENANT_ID).strip() or DEFAULT_TENANT_ID
    if role not in allowed_roles:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Role '{role}' is forbidden from {request.method} {request.url.path}.",
        )
    return role, tenant_id


def _build_agent_card(base_url: str, secret: str) -> A2AAgentCard:
    unsigned = {
        "name": "DevWorkspace Ops Crew",
        "description": "Autonomous Engineering & Ops Platform (SRE, AppSec, FinOps, Governance, Workspace Ops).",
        "url": base_url.rstrip("/") or "http://localhost:8000",
        "version": "1.0.1",
        "protocol_version": "1.0.1",
        "capabilities": {"streaming": True, "pushNotifications": False, "stateTransitionHistory": True},
        "skills": [
            {"id": "sre_incident_triage", "name": "Incident SRE Diagnosis", "tags": ["sre", "prometheus", "tempo"]},
            {"id": "appsec_falsifier", "name": "AppSec Triage & Falsification", "tags": ["security", "osv", "cve"]},
            {"id": "finops_guardian", "name": "FinOps Token Guardian", "tags": ["finops", "cost"]},
            {"id": "spec_drift_release", "name": "Spec Drift & Release Captain", "tags": ["governance", "release"]},
            {"id": "workspace_ops", "name": "Workspace Ops & Knowledge Graph", "tags": ["workspace", "rag", "graph"]},
        ],
        "authentication": {"schemes": ["Bearer"], "jwt_algorithm": "HS256"},
    }
    signature = sign_agent_card_jws(unsigned, secret)
    return A2AAgentCard(**unsigned, jws_signature=signature)


def create_a2a_router(settings: Any, event_bus: KafkaEventBus) -> APIRouter:
    """Create the A2A v1.0.1 router mounted on api-gateway."""
    router = APIRouter(tags=["a2a"])

    @router.get("/.well-known/agent-card.json")
    async def get_agent_card(request: Request) -> JSONResponse:
        if not getattr(settings, "a2a_enabled", True):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="A2A protocol is disabled.")
        card = _build_agent_card(str(request.base_url), str(settings.jwt_secret_key))
        return JSONResponse(
            content=card.model_dump(mode="json"),
            headers={"X-A2A-Signature": card.jws_signature or ""},
        )

    @router.post("/api/v1/a2a/tasks")
    async def create_a2a_task(
        payload: A2ATaskCreateRequest,
        request: Request,
        stream: bool = Query(default=False),
    ) -> Any:
        if not getattr(settings, "a2a_enabled", True):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="A2A protocol is disabled.")
        _, caller_tenant = _extract_a2a_identity(request, settings, _CREATE_ROLES)
        effective_tenant = caller_tenant if caller_tenant != DEFAULT_TENANT_ID else (payload.tenant_id or DEFAULT_TENANT_ID)

        meta = dict(payload.metadata or {})
        requires_hitl = bool(meta.get("requires_hitl")) or bool(meta.get("hitl_action_id"))
        hitl_action_id = str(meta["hitl_action_id"]) if meta.get("hitl_action_id") else (f"hitl_{uuid4().hex[:10]}" if requires_hitl else None)

        task = A2ATaskState(tenant_id=effective_tenant, status="submitted", hitl_action_id=hitl_action_id)
        transitions: list[A2ATaskState] = [task]

        working = task.model_copy(update={"status": "working", "updated_at": datetime.now(UTC)})
        transitions.append(working)

        if requires_hitl:
            final_task = working.model_copy(
                update={
                    "status": "input-required",
                    "hitl_action_id": hitl_action_id,
                    "artifacts": [{"type": "hitl_gate", "hitl_action_id": hitl_action_id, "detail": "Awaiting human approval"}],
                    "updated_at": datetime.now(UTC),
                }
            )
        else:
            final_task = working.model_copy(
                update={
                    "status": "completed",
                    "artifacts": [{"type": "text", "content": f"Processed A2A task: {payload.prompt[:200]}"}],
                    "updated_at": datetime.now(UTC),
                }
            )
        transitions.append(final_task)
        _A2A_TASKS[final_task.task_id] = final_task

        await event_bus.publish(
            topic=TOPIC_A2A_TASK_UPDATED,
            event_type=TOPIC_A2A_TASK_UPDATED,
            key=final_task.task_id,
            payload=final_task.model_dump(mode="json"),
        )

        accept = request.headers.get("accept", "").lower()
        if stream or "text/event-stream" in accept:
            async def _event_stream() -> AsyncIterator[str]:
                for state in transitions:
                    yield f"event: task_status\ndata: {json.dumps(state.model_dump(mode='json'))}\n\n"
            return StreamingResponse(_event_stream(), media_type="text/event-stream")

        return final_task.model_dump(mode="json")

    @router.get("/api/v1/a2a/tasks/{task_id}")
    async def get_a2a_task(task_id: str, request: Request) -> dict[str, Any]:
        if not getattr(settings, "a2a_enabled", True):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="A2A protocol is disabled.")
        _, caller_tenant = _extract_a2a_identity(request, settings, _READ_ROLES)
        task = _A2A_TASKS.get(task_id)
        if task is None or task.tenant_id != caller_tenant:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"A2A task '{task_id}' not found.")
        if task.hitl_action_id and task.status not in _TERMINAL_STATUSES and task.status != "input-required":
            task = update_a2a_task_status(task_id, "input-required", hitl_action_id=task.hitl_action_id)
        return task.model_dump(mode="json")

    return router
