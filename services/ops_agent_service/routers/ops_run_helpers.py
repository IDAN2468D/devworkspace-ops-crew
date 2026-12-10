"""Helper functions and request schema for /api/v1/ops/run endpoints."""

from __future__ import annotations

import logging
from typing import Any

import httpx
from fastapi import HTTPException, Request
from pydantic import Field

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
