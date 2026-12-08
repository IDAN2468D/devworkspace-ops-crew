"""HITL-gated Canva write tools (create & export) with live MCP execution."""

from __future__ import annotations

import asyncio
import json
import os
from typing import Any

from pydantic import BaseModel, Field

from services.ops_agent_service.tools.registry import (
    _enqueue_hitl,
    enforce_tool_rbac,
    settings,
    validate_tool_args,
)


class CanvaCreateDesignArgs(BaseModel):
    brief: str = Field(..., min_length=3, max_length=4000)
    design_format: str = Field(default="", max_length=120)


class CanvaExportDesignArgs(BaseModel):
    design_id: str = Field(..., min_length=5, max_length=64)
    export_format: str = Field(default="pdf", pattern=r"^(pdf|png|jpg|pptx)$")


def request_canva_create_design(brief: str, design_format: str = "") -> str:
    """Queue a new Canva design creation for explicit HITL approval (Approve/Reject in Telegram)."""
    enforce_tool_rbac("request_canva_create_design")
    args = validate_tool_args(CanvaCreateDesignArgs, brief=brief, design_format=design_format)
    payload: dict[str, Any] = {"brief": args.brief}
    if args.design_format.strip():
        payload["format"] = args.design_format.strip()
    fmt_label = f" ({args.design_format.strip()})" if args.design_format.strip() else ""
    summary = f"יצירת עיצוב חדש ב-Canva{fmt_label}: {args.brief[:120]}"
    return _enqueue_hitl("CreativeAndBrandStudioAgent", "canva_create_design", summary, payload)


def request_canva_export_design(design_id: str, export_format: str = "pdf") -> str:
    """Queue a Canva design export (PDF/PNG/JPG/PPTX) for HITL approval in Telegram."""
    enforce_tool_rbac("request_canva_export_design")
    args = validate_tool_args(
        CanvaExportDesignArgs,
        design_id=design_id.strip(),
        export_format=export_format.strip().lower(),
    )
    payload = {"design_id": args.design_id, "format": args.export_format}
    summary = f"ייצוא עיצוב Canva ({args.design_id}) לפורמט {args.export_format.upper()}"
    return _enqueue_hitl("CreativeAndBrandStudioAgent", "canva_export_design", summary, payload)


def _extract_mcp_json(result: Any) -> dict[str, Any]:
    content = getattr(result, "content", None) or []
    for item in content:
        text = getattr(item, "text", None)
        if isinstance(text, str) and text.strip():
            try:
                parsed = json.loads(text)
                if isinstance(parsed, dict):
                    return parsed
                return {"raw": parsed}
            except json.JSONDecodeError:
                return {"raw": text}
    return {"raw": str(result)}


async def execute_canva_write_live(operation: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Execute an HITL-approved Canva create or export operation via live Canva MCP."""
    if not (settings.use_real_mcp and settings.mcp_canva_cmd):
        return {"mode": "mock_fallback", "operation": operation, "payload": payload}

    from agno.tools.mcp import MCPTools

    async with MCPTools(
        command=settings.mcp_canva_cmd,
        env=dict(os.environ),
        include_tools=["create-design", "get-create-design-async-job", "export-design"],
        timeout_seconds=30,
    ) as mcp:
        if operation == "create":
            call_args: dict[str, Any] = {
                "brief": str(payload.get("brief") or "New Canva design"),
                "user_intent": "Create Canva design approved via HITL",
            }
            if payload.get("format"):
                call_args["format"] = str(payload["format"])
            res = _extract_mcp_json(await mcp.session.call_tool("create-design", call_args))
            job_id = res.get("job_id")
            token = res.get("continuation_token")
            for _ in range(10):
                if not (job_id and token):
                    break
                wait_s = min(float((res.get("polling_policy") or {}).get("wait_seconds", 6)), 10.0)
                await asyncio.sleep(max(wait_s, 3.0))
                poll = _extract_mcp_json(
                    await mcp.session.call_tool(
                        "get-create-design-async-job",
                        {"job_id": job_id, "continuation_token": token, "user_intent": "Poll design creation"},
                    )
                )
                res = poll
                token = poll.get("continuation_token") or token
                status = str(poll.get("status") or "").lower()
                if status in ("completed", "success", "failed") or poll.get("designs") or poll.get("design"):
                    break
            return {"mode": "live_canva_mcp", "operation": "create", "result": res}

        if operation == "export":
            design_id = str(payload.get("design_id") or "").strip()
            fmt = str(payload.get("format") or "pdf").lower()
            res = _extract_mcp_json(
                await mcp.session.call_tool(
                    "export-design",
                    {
                        "design_id": design_id,
                        "format": {"type": fmt},
                        "user_intent": f"Export Canva design {design_id} as {fmt} after HITL approval",
                    },
                )
            )
            return {"mode": "live_canva_mcp", "operation": "export", "result": res}

    raise ValueError(f"Unsupported Canva operation: {operation}")
