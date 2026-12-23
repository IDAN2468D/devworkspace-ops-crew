"""MCP Gateway tool #58: pc_vision_debug (admin-only, HITL-gated, sensitive window guard)."""

from __future__ import annotations

from typing import Any

from services.ops_agent_service.agents_vision_debug import diagnose_pc_screen
from shared.schemas_vision_debug import VisionDebugRequest


def pc_vision_debug(
    prompt: str = "Explain the error on screen",
    window_title: str = "",
    copy_fix_to_clipboard: bool = False,
    dry_run: bool = True,
    hitl_approved: bool = False,
    caller_role: str = "viewer",
    tenant_id: str = "default",
) -> dict[str, Any]:
    """Diagnose active PC screen with sensitive-window privacy block and HITL gating."""
    req = VisionDebugRequest(
        prompt=prompt,
        window_title=window_title,
        copy_fix_to_clipboard=copy_fix_to_clipboard,
        dry_run=dry_run,
        hitl_approved=hitl_approved,
        tenant_id=tenant_id,
    )
    diagnosis = diagnose_pc_screen(req, caller_role=caller_role)
    return diagnosis.model_dump(mode="json")
