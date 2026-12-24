"""Telegram `/focus start|status|stop` command handler & non-critical alert mute filter."""

from __future__ import annotations

from typing import Any

from services.local_pc_bridge.focus_guard_router import DEFAULT_FOCUS_MANAGER, FocusSessionManager
from services.notification_service.services.dispatcher import resolve_hook
from services.notification_service.services.pc_actions import resolve_pc_admin_role
from services.notification_service.services.telegram_client import _telegram_send_safe
from shared.rbac import Role
from shared.schemas_pc_focus import FocusSessionRequest

FOCUS_HELP_LINE = "- `/focus [start <min> [--live] | status | stop]` — מצב פוקוס עמוק (השתקת לא-קריטי, עקיפת `CRITICAL`)"


def should_suppress_for_focus(
    severity: str,
    *,
    manager: FocusSessionManager | None = None,
) -> bool:
    """Return True only when a focus session is active and severity is non-CRITICAL."""
    if (severity or "").strip().upper() == "CRITICAL":
        return False
    mgr = manager or DEFAULT_FOCUS_MANAGER
    state = mgr.status()
    if state.active and state.muted_non_critical:
        mgr.record_muted()
        return True
    return False


async def handle_focus_command(
    chat_id: str,
    raw_args: str = "",
    *,
    user_role: str | Role = Role.VIEWER,
    user_id: int | str | None = None,
    requested_by: str = "telegram_user",
    tenant_id: str = "default",
    manager: FocusSessionManager | None = None,
    send_fn: Any | None = None,
) -> dict[str, Any]:
    """Handle Telegram `/focus start|status|stop` with admin RBAC on start/stop."""
    sender = send_fn or resolve_hook("_telegram_send_safe", _telegram_send_safe)
    mgr = manager or DEFAULT_FOCUS_MANAGER
    tokens = (raw_args or "").strip().split()
    sub = tokens[0].lower() if tokens else "status"

    if sub == "status":
        st = mgr.status()
        status_txt = f"פעיל (`{st.remaining_seconds // 60}m` נותרו, הושתקו `{st.muted_count}`)" if st.active else "כבוי"
        await sender(chat_id, f"🎯 **מצב פוקוס:** {status_txt}")
        return {"ok": True, "source": "telegram", "type": "focus_status", "state": st.model_dump(mode="json")}

    role = resolve_pc_admin_role(user_role, chat_id=chat_id, user_id=user_id)
    if role is not Role.ADMIN:
        await sender(chat_id, f"⛔ גישה נדחתה (403): `/focus {sub}` מותר ל-`admin` בלבד.")
        return {"ok": False, "status_code": 403, "source": "telegram", "type": "focus_forbidden", "error": "forbidden_admin_only"}

    if sub == "start":
        duration = 25
        dry_run = "--live" not in tokens[1:]
        apps = [t for t in tokens[1:] if not t.startswith("--") and not t.isdigit()]
        for tok in tokens[1:]:
            if tok.isdigit():
                duration = int(tok)
                break
        if duration < 5 or duration > 180:
            await sender(chat_id, "⚠️ משך סשן פוקוס חייב להיות בין `5` ל-`180` דקות.")
            return {"ok": False, "status_code": 422, "source": "telegram", "type": "focus_start", "error": "invalid_duration"}
        req = FocusSessionRequest(
            duration_minutes=duration, apps_to_close=apps, dry_run=dry_run,
            role="admin", tenant_id=tenant_id, requested_by=requested_by,
        )
        st, _ = mgr.start(req)
        mode_lbl = "Dry-Run" if st.dry_run else "Live"
        await sender(
            chat_id,
            f"🎯 **סשן פוקוס הופעל ({duration} דקות, {mode_lbl})**\n"
            f"• התראות לא-קריטיות מושתקות | התראות `CRITICAL` ממשיכות כרגיל.",
        )
        return {"ok": True, "source": "telegram", "type": "focus_start", "state": st.model_dump(mode="json")}

    if sub == "stop":
        st, summary = mgr.stop(tenant_id=tenant_id)
        await sender(chat_id, f"🏁 **סשן הפוקוס הסתיים.** התראות שהושתקו: `{summary.muted_count}`.")
        return {"ok": True, "source": "telegram", "type": "focus_stop", "state": st.model_dump(mode="json"), "summary": summary.model_dump(mode="json")}

    await sender(chat_id, f"🎯 שימוש:\n{FOCUS_HELP_LINE}")
    return {"ok": False, "status_code": 400, "source": "telegram", "type": "focus_help", "error": "unknown_subcommand"}
