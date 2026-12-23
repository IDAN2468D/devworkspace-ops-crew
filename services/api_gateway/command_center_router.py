"""API Gateway router for the Live Ops Control Plane Command Center."""

from __future__ import annotations

import os
from typing import Any, Literal

import httpx
from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field

from services.mcp_server_service.tools_pc_bridge import PCBridgeClient
from services.notification_service.services.briefing_v2_aggregator import (
    DEFAULT_CITY,
    build_proactive_briefing,
)
from services.notification_service.services.macro_catalog import load_macro_catalog
from shared.auth_utils import DEFAULT_TENANT_ID, decode_jwt_token
from shared.rbac import Role, parse_role

DECIDE_ALLOWED_ROLES = frozenset({Role.DEVELOPER, Role.ADMIN})
BRIDGE_TIMEOUT_SECONDS = 5.0


class BriefingTriggerRequest(BaseModel):
    mode: Literal["morning", "drive"] = "morning"
    city: str = Field(default=DEFAULT_CITY, max_length=80)


class HitlDecisionRequest(BaseModel):
    approve: bool
    reviewer: str = Field(default="control-plane", min_length=1, max_length=80)
    note: str = Field(default="", max_length=300)


def _extract_role_and_tenant(request: Request, settings: Any) -> tuple[Role, str]:
    auth_header = request.headers.get("authorization", "")
    if auth_header.lower().startswith("bearer "):
        token = auth_header[7:].strip()
        claims = decode_jwt_token(token, settings.jwt_secret_key, settings.jwt_algorithm)
        role = parse_role(claims.get("role"), default=Role.VIEWER)
        tenant_id = str(claims.get("tenant_id") or DEFAULT_TENANT_ID).strip() or DEFAULT_TENANT_ID
        return role, tenant_id
    raw_role = request.headers.get("x-user-role", "").strip()
    if not raw_role:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required for HITL decisions (developer or admin).",
        )
    role = parse_role(raw_role, default=Role.VIEWER)
    tenant_id = request.headers.get("x-tenant-id", "").strip() or DEFAULT_TENANT_ID
    return role, tenant_id


async def _fetch_pending_hitl(hitl_base_url: str, timeout_s: float = 4.0) -> dict[str, Any]:
    url = f"{hitl_base_url.rstrip('/')}/api/v1/hitl/pending"
    try:
        async with httpx.AsyncClient(timeout=timeout_s) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            data = resp.json()
        items = data if isinstance(data, list) else (data.get("items") or data.get("pending") or [])
        return {"online": True, "count": len(items), "items": items[:25]}
    except Exception as exc:
        return {"online": False, "count": 0, "items": [], "error_type": type(exc).__name__}


async def _fetch_pc_bridge_status(settings: Any) -> dict[str, Any]:
    url = str(getattr(settings, "pc_bridge_url", "") or os.getenv("PC_BRIDGE_URL", "")).strip()
    secret = str(getattr(settings, "pc_bridge_secret", "") or os.getenv("PC_BRIDGE_SECRET", "")).strip()
    enabled_env = os.getenv("PC_BRIDGE_ENABLED", "false").strip().lower() in {"1", "true", "yes"}
    enabled = bool(getattr(settings, "pc_bridge_enabled", enabled_env))
    if not (enabled and url and secret):
        return {"online": False, "mode": "unconfigured"}
    try:
        client = PCBridgeClient(url, secret, timeout_seconds=BRIDGE_TIMEOUT_SECONDS)
        stats = await client.get_stats()
        return {
            "online": True,
            "mode": "live",
            "cpu_percent": stats.get("cpu_percent", 0),
            "ram_percent": stats.get("ram_percent", 0),
            "disk_free_gb": stats.get("disk_free_gb", 0),
        }
    except Exception as exc:
        return {"online": False, "mode": "offline", "error_type": type(exc).__name__}


def create_command_center_router(settings: Any) -> APIRouter:
    """Create Live Command Center endpoints mounted under /api/v1/control-plane."""
    router = APIRouter(prefix="/api/v1/control-plane", tags=["control-plane"])

    @router.get("/status")
    async def get_command_center_status() -> dict[str, Any]:
        hitl = await _fetch_pending_hitl(settings.hitl_service_url)
        pc_bridge = await _fetch_pc_bridge_status(settings)
        macros_map = load_macro_catalog(os.getenv("MACRO_CATALOG_JSON", ""))
        macros = [
            {
                "name": m.name,
                "title": m.name,
                "description": m.description,
                "requires_hitl": any(s.kind in ("pc_open", "phone_open") for s in m.steps),
                "steps_count": len(m.steps),
            }
            for m in macros_map.values()
        ]
        return {
            "ok": True,
            "read_only": True,
            "hitl": hitl,
            "pc_bridge": pc_bridge,
            "macros": macros,
        }

    @router.post("/briefing")
    async def trigger_control_plane_briefing(body: BriefingTriggerRequest) -> dict[str, Any]:
        report = await build_proactive_briefing(mode=body.mode, city=body.city)
        return report.model_dump(mode="json")

    @router.post("/hitl/{action_id}/decide")
    async def decide_hitl_from_control_plane(
        action_id: str,
        body: HitlDecisionRequest,
        request: Request,
    ) -> dict[str, Any]:
        role, tenant_id = _extract_role_and_tenant(request, settings)
        if role not in DECIDE_ALLOWED_ROLES:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{role.value}' is forbidden from deciding HITL actions.",
            )
        url = f"{settings.hitl_service_url.rstrip('/')}/api/v1/hitl/{action_id}/decide"
        headers = {"X-User-Role": role.value, "X-Tenant-ID": tenant_id}
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                resp = await client.post(
                    url,
                    json={
                        "approve": body.approve,
                        "reviewer": body.reviewer,
                        "note": body.note,
                    },
                    headers=headers,
                )
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"hitl-service unavailable ({type(exc).__name__})",
            ) from exc
        if resp.status_code >= 400:
            raise HTTPException(status_code=resp.status_code, detail=resp.text[:300])
        return {"ok": True, "action_id": action_id, "approved": body.approve, "result": resp.json()}

    return router
