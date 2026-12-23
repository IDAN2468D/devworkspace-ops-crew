"""MCP Gateway tool #60: voice_dispatch_macro (preview Read-Only, execute admin + confirmed)."""

from __future__ import annotations

from typing import Any

from services.voice_agent.tools_handsfree import dispatch_voice_macro


async def voice_dispatch_macro(
    action: str = "preview",
    macro_name: str = "morning_work",
    confirmed: bool = False,
    role: str = "operator",
    confirmation_code: str = "",
    tenant_id: str = "default",
) -> dict[str, Any]:
    """Preview or execute a context macro from a voice workflow (MCP #60)."""
    act = (action or "preview").strip().lower()
    if act == "preview":
        res = await dispatch_voice_macro(
            macro_name=macro_name,
            confirmed=False,
            role=role,
            confirmation_code=confirmation_code,
            tenant_id=tenant_id,
        )
        res["ok"] = True
        res["dry_run"] = True
        res["action"] = "preview"
        return res
    if act == "execute":
        return await dispatch_voice_macro(
            macro_name=macro_name,
            confirmed=confirmed,
            role=role,
            confirmation_code=confirmation_code,
            tenant_id=tenant_id,
        )
    return {
        "ok": False,
        "status": "invalid_action",
        "error_code": "INVALID_ACTION",
        "action": act,
    }
