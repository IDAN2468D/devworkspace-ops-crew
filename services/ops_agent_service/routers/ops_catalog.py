"""Operational integration endpoints (Canva HITL execution, MCP reconnect, catalog)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from services.ops_agent_service.agents import build_fast_ops_agent, build_ops_supervisor
from services.ops_agent_service.mcp_connectors import build_mcp_bundle

router = APIRouter()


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
