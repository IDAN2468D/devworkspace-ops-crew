"""MCP Gateway tool #57: Zero-Trust Smart File Drop Relay (admin only, HITL for pull)."""

from __future__ import annotations

from typing import Any

from services.local_pc_bridge.file_relay_executors import (
    list_drop_files,
    read_drop_file,
    save_drop_file,
)


def file_drop_relay(
    action: str = "list",
    filename: str = "",
    content_base64: str = "",
    index_in_rag: bool = False,
    dry_run: bool = True,
    hitl_approved: bool = False,
    caller_role: str = "viewer",
) -> dict[str, Any]:
    """List, push, or pull validated files via the allowlisted Windows drop directory."""
    role = (caller_role or "viewer").strip().lower()
    if role != "admin":
        return {
            "ok": False,
            "status_code": 403,
            "error": "forbidden_admin_only",
            "detail": "file_drop_relay requires admin role.",
        }
    act = (action or "list").strip().lower()
    if act == "list":
        return list_drop_files().model_dump(mode="json")
    if act == "push":
        return save_drop_file(
            filename,
            content_base64,
            index_in_rag=index_in_rag,
            dry_run=dry_run,
        ).model_dump(mode="json")
    if act == "pull":
        return read_drop_file(
            filename,
            dry_run=dry_run,
            hitl_approved=hitl_approved,
        ).model_dump(mode="json")
    return {"ok": False, "status_code": 400, "error": "invalid_action", "action": act}
