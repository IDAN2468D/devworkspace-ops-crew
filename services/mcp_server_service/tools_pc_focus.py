"""MCP Gateway tool #61: pc_focus_session (start/stop admin, status Read-Only)."""

from __future__ import annotations

from typing import Any

from services.local_pc_bridge.focus_guard_router import DEFAULT_FOCUS_MANAGER
from shared.schemas_pc_focus import FocusSessionRequest


def pc_focus_session(
    action: str = "status",
    duration_minutes: int = 25,
    apps_to_close: list[str] | None = None,
    dry_run: bool = True,
    role: str = "viewer",
    tenant_id: str = "default",
) -> dict[str, Any]:
    """Manage a bounded Deep Work / Pomodoro focus session (MCP #61)."""
    act = (action or "status").strip().lower()
    if act == "status":
        st = DEFAULT_FOCUS_MANAGER.status()
        return {
            "ok": True,
            "active": st.active,
            "remaining_seconds": st.remaining_seconds,
            "muted_count": st.muted_count,
            "session_id": st.session_id,
            "dry_run": st.dry_run,
        }
    if (role or "viewer").strip().lower() != "admin":
        return {
            "ok": False,
            "status_code": 403,
            "error_code": "FORBIDDEN_ROLE",
            "detail": f"Focus action '{act}' requires admin role.",
        }
    if act == "start":
        if duration_minutes < 5 or duration_minutes > 180:
            return {"ok": False, "status_code": 422, "error_code": "INVALID_DURATION"}
        req = FocusSessionRequest(
            duration_minutes=duration_minutes,
            apps_to_close=list(apps_to_close or []),
            dry_run=dry_run,
            role="admin",
            tenant_id=tenant_id,
        )
        st, summary = DEFAULT_FOCUS_MANAGER.start(req)
        return {**st.model_dump(mode="json"), "summary": summary.model_dump(mode="json")}
    if act == "stop":
        st, summary = DEFAULT_FOCUS_MANAGER.stop(tenant_id=tenant_id)
        return {**st.model_dump(mode="json"), "summary": summary.model_dump(mode="json")}
    return {"ok": False, "status_code": 400, "error_code": "INVALID_ACTION", "action": act}
