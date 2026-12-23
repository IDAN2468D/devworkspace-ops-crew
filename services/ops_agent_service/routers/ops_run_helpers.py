"""Helper functions and request schema for /api/v1/ops/run endpoints."""

from __future__ import annotations

import logging
from typing import Any

import httpx
from agno.agent import Agent
from agno.models.google import Gemini
from agno.team import Team
from fastapi import HTTPException, Request
from pydantic import Field

from services.ops_agent_service.agents_pc_ops import build_local_pc_ops_agent
from services.ops_agent_service.agents_phone_ops import build_phone_ops_agent, is_phone_ops_prompt
from services.ops_agent_service.agents_vision_debug import is_vision_debug_prompt
from services.ops_agent_service.domain_router import classify_domains
from services.ops_agent_service.mcp_client import (
    MCP_CALLER_HEADER,
    MCP_ORIGIN_HEADER,
    MCP_SERVER_ORIGIN,
    OPS_AGENT_CALLER,
    is_mcp_recursion_origin,
)
from services.ops_agent_service.model_router import is_rate_limit_text
from shared.schemas import OpsRunRequest, PendingAction

logger = logging.getLogger(__name__)


class OpsRunWithSessionRequest(OpsRunRequest):
    session_id: str = Field(default="default", description="מזהה שיחה לזיכרון מתמשך")


def _is_rate_limit_error_text(text: str) -> bool:
    """Detect Gemini 429 RESOURCE_EXHAUSTED JSON payloads returned inline by Agno."""
    return is_rate_limit_text(text)


async def _invoke_runner_with_model(runner: Any, model_id: str, prompt: str) -> Any:
    model_obj = getattr(runner, "model", None)
    if model_obj is not None and hasattr(model_obj, "id"):
        model_obj.id = model_id
    return await runner.arun(prompt)


async def _synthesize_executed_actions_summary(
    prompt: str,
    executed_actions: list[PendingAction],
    *,
    google_api_key: str,
    gemini_model_id: str,
) -> str:
    """Produce a clean Hebrew summary when sub-agents succeeded but coordinator synthesis hit 429."""
    bullet_lines = [f"- [{a.action_type}] {a.summary}" for a in executed_actions]
    deterministic = "המשימה בוצעה בהצלחה! הפעולות הבאות הושלמו אוטומטית:\n" + "\n".join(bullet_lines)
    if not google_api_key:
        return deterministic
    synth_prompt = (
        f"בקשת המשתמש: {prompt}\n"
        f"הפעולות שבוצעו בפועל על ידי הסוכנים:\n" + "\n".join(bullet_lines) + "\n\n"
        "כתוב תשובה קצרה, טבעית וברורה בעברית המסכמת למשתמש שהבקשה טופלה ומה בוצע."
    )
    model_id = gemini_model_id or "gemini-3.5-flash-lite"
    async with httpx.AsyncClient(timeout=15.0) as client:
        try:
            resp = await client.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model_id}:generateContent",
                params={"key": google_api_key},
                json={"contents": [{"parts": [{"text": synth_prompt}]}]},
            )
            if resp.status_code == 200:
                candidates = resp.json().get("candidates") or []
                if candidates:
                    parts = (candidates[0].get("content") or {}).get("parts") or []
                    text = "".join(str(p.get("text", "")) for p in parts).strip()
                    if text:
                        return text
        except Exception as exc:
            logger.debug("Fallback synthesis on %s failed: %s", model_id, exc)
    return deterministic


def _extract_mcp_headers(request: Request) -> tuple[str, str, str]:
    """Extract MCP origin/tenant/auth headers and reject recursive invoke_ops_crew hops."""
    origin = request.headers.get(MCP_ORIGIN_HEADER, "").strip()
    caller = request.headers.get(MCP_CALLER_HEADER, "").strip().lower()
    if origin.lower() == MCP_SERVER_ORIGIN and (
        caller == OPS_AGENT_CALLER or is_mcp_recursion_origin()
    ):
        raise HTTPException(
            status_code=409,
            detail="Recursive invoke_ops_crew call blocked (X-MCP-Origin: mcp-server-service)",
        )
    return (
        origin,
        request.headers.get("x-tenant-id", "").strip(),
        request.headers.get("authorization", "").strip(),
    )


def is_pc_ops_prompt(prompt: str) -> bool:
    """Return True when bilingual domain routing classifies the prompt as local PC, vision debug, or phone ops."""
    return "pc_ops" in classify_domains(prompt) or is_phone_ops_prompt(prompt) or is_vision_debug_prompt(prompt)


def resolve_ops_runner(ops_main: Any, *, use_fast: bool, prompt: str) -> Any:
    """Select AndroidPhoneOpsAgent / LocalPCOpsAgent for device prompts, else FastOpsAgent / OpsSupervisor."""
    base = ops_main.state.get("fast_agent") if use_fast else ops_main.state.get("supervisor")
    if use_fast and isinstance(base, Agent) and (is_phone_ops_prompt(prompt) or "pc_ops" in classify_domains(prompt)):
        model = Gemini(
            id=ops_main.settings.gemini_model_id,
            api_key=ops_main.settings.google_api_key or None,
            retries=1,
            delay_between_retries=2,
            exponential_backoff=True,
        )
        return build_phone_ops_agent(model) if is_phone_ops_prompt(prompt) else build_local_pc_ops_agent(model)
    bundle = ops_main.state.get("mcp_bundle")
    if bundle is not None:
        try:
            if use_fast and ops_main.settings.fast_ops_dynamic_tool_filter and isinstance(base, Agent):
                return ops_main.build_fast_ops_agent(bundle, prompt=prompt)
            if not use_fast and isinstance(base, Team):
                return ops_main.build_ops_supervisor(bundle, prompt=prompt)
        except TypeError:
            pass
    return base
