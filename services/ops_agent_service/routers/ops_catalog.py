"""Operational integration endpoints (Canva HITL, MCP reconnect, Playbooks & Service Catalog)."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from services.ops_agent_service.agents import build_fast_ops_agent, build_ops_supervisor
from services.ops_agent_service.mcp_connectors import build_mcp_bundle
from services.ops_agent_service.playbook_compiler import (
    PlaybookValidationError,
    build_playbook_hitl_payload,
    compile_nl_to_playbook,
    export_playbook,
)
from services.ops_agent_service.service_catalog import (
    MICROSERVICES,
    service_catalog,
    suggest_remediation,
)

router = APIRouter()


class PlaybookCompileRequest(BaseModel):
    description: str = Field(..., min_length=1)
    tenant_id: str | None = None
    name: str | None = None
    fmt: Literal["yaml", "json"] = "yaml"
    requested_by: str | None = None


@router.post("/api/v1/playbooks/compile")
async def compile_playbook_endpoint(body: PlaybookCompileRequest, request: Request) -> dict[str, Any]:
    """Compile a Hebrew/English NL automation request into a validated PlaybookDAG + HITL MEDIUM payload."""
    tenant_id = (body.tenant_id or request.headers.get("x-tenant-id") or "default").strip() or "default"
    requested_by = (body.requested_by or request.headers.get("x-user-role") or "developer").strip() or "developer"
    try:
        dag = compile_nl_to_playbook(body.description, tenant_id=tenant_id, name=body.name, enabled=False)
    except PlaybookValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {
        "status": "compiled",
        "playbook": dag.model_dump(mode="json"),
        "format": body.fmt,
        "exported": export_playbook(dag, fmt=body.fmt),
        "hitl_activation": build_playbook_hitl_payload(dag, requested_by=requested_by),
    }


@router.get("/api/v1/catalog/scorecards")
async def get_catalog_scorecards(
    service_name: str = "all",
    repo_root: str | None = None,
) -> dict[str, Any]:
    """Return Production-Readiness Scorecards (Gold/Silver/Bronze/NeedsAction) for one or all 10 microservices."""
    target = (service_name or "all").strip()
    if target.lower() in {"all", "*"}:
        cards = service_catalog.list_scorecards(repo_root=repo_root)
        tiers = {"Gold": 0, "Silver": 0, "Bronze": 0, "NeedsAction": 0}
        for card in cards:
            tiers[card.tier] += 1
        return {
            "status": "ok",
            "total_services": len(MICROSERVICES),
            "tier_summary": tiers,
            "scorecards": [c.model_dump(mode="json") for c in cards],
        }
    try:
        card = service_catalog.get_scorecard(target, repo_root=repo_root)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {
        "status": "ok",
        "scorecard": card.model_dump(mode="json"),
        "remediation": suggest_remediation(card),
    }


@router.get("/api/v1/catalog/scorecards/{service_name}")
async def get_single_service_scorecard(service_name: str, repo_root: str | None = None) -> dict[str, Any]:
    """Return a single microservice Production-Readiness Scorecard and optional remediation."""
    return await get_catalog_scorecards(service_name=service_name, repo_root=repo_root)


@router.post("/api/v1/ops/canva/execute")
async def execute_canva_hitl_action(body: dict[str, Any]) -> dict[str, Any]:
    from services.ops_agent_service.tools.canva import execute_canva_write_live

    op = str(body.get("operation") or "").strip().lower()
    payload = dict(body.get("payload") or {})
    if op not in ("create", "export"):
        raise HTTPException(status_code=400, detail=f"Unsupported Canva operation: {op}")
    return await execute_canva_write_live(op, payload)


@router.post("/api/v1/mcp/google/reconnect")
async def reconnect_google_mcp() -> dict[str, Any]:
    from services.ops_agent_service import main as ops_main

    old_bundle = ops_main.state.get("mcp_bundle")
    if old_bundle:
        await old_bundle.close()
    new_bundle = build_mcp_bundle()
    await new_bundle.connect()
    ops_main.state["mcp_bundle"] = new_bundle
    ops_main.state["supervisor"] = build_ops_supervisor(new_bundle)
    ops_main.state["fast_agent"] = build_fast_ops_agent(new_bundle)
    return {"reconnected": True, "use_real_mcp": ops_main.settings.use_real_mcp}
