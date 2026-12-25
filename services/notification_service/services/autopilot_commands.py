"""Phase 36: Telegram `/autopilot` command handlers (plan, status, abort)."""

from __future__ import annotations

import inspect
import logging
import os
import re
from collections.abc import Callable
from typing import Any
from uuid import uuid4

from services.mcp_server_service.tools_pc_bridge import PCBridgeClientProtocol
from services.notification_service.channels import build_telegram_payload
from services.notification_service.services import pc_actions, pc_commands
from services.notification_service.services.dispatcher import resolve_hook
from services.notification_service.services.telegram_client import _telegram_send_safe
from shared.events_topics import TOPIC_PC_BRIDGE_KILLED
from shared.rbac import Role

logger = logging.getLogger(__name__)
AUTOPILOT_COMMANDS = frozenset({"/autopilot"})
AUTOPILOT_APPROVAL_ACTION = "pc_autopilot_execute_plan"
AUTOPILOT_HELP_LINE = "- `/autopilot [plan <מטרה> | status <plan_id> | abort]` — אוטומציית דסקטופ רב-שלבית (`HITL CRITICAL`)"
_SECRET_RE = re.compile(r"(?:sk-[A-Za-z0-9_-]{8,}|Bearer\s+[A-Za-z0-9._-]+|ghp_[A-Za-z0-9]{10,})", re.IGNORECASE)


def _as_dict(v: Any) -> dict[str, Any]:
    return v.model_dump(mode="json") if hasattr(v, "model_dump") else (dict(v) if isinstance(v, dict) else {})


def _clean(text: Any, limit: int = 120) -> str:
    return _SECRET_RE.sub("[REDACTED]", str(text or "").strip())[:limit]


async def _fail(sender: Any, chat_id: str, msg: str, sub: str, code: int, error_code: str) -> dict[str, Any]:
    await sender(chat_id, msg)
    return {"ok": False, "status_code": code, "source": "telegram", "type": f"autopilot_{sub}", "error_code": error_code}


async def _invoke_mcp(action: str, *, mcp_caller: Callable[..., Any] | None, **kwargs: Any) -> dict[str, Any] | None:
    fn = mcp_caller
    if fn is None:
        try:
            from services.mcp_server_service.tools_pc_autopilot import pc_computer_use_autopilot
        except ImportError:
            return None
        fn = pc_computer_use_autopilot
    res = fn(action=action, **kwargs)
    return _as_dict(await res if inspect.isawaitable(res) else res)


def _format_plan_card(plan: dict[str, Any], action_id: str, hitl_enqueued: bool) -> str:
    steps = list(plan.get("steps") or [])[:8]
    pid = _clean(plan.get("plan_id") or action_id, 64)
    lines = [
        "🤖 **תוכנית Desktop Autopilot (תצוגה מקדימה)**",
        f"• מזהה תוכנית: `{pid}` | `dry_run=True` | `executed=False`",
        f"• מדיניות HITL: `{AUTOPILOT_APPROVAL_ACTION}` (`CRITICAL`, `allow_auto_approve=false`, `TTL=600s`)",
        f"🚨 **אזהרה:** לא יבוצעו קליקים/הקלדות ללא אישור ידני מפורש.\n\n**צעדים מתוכננים ({len(steps)}):**",
    ]
    for i, step in enumerate(steps, start=1):
        s = _as_dict(step)
        detail = _clean(s.get("description") or s.get("text") or s.get("window_title") or s.get("keys") or "", 90)
        lines.append(f"{i}. `{_clean(s.get('action') or 'step', 24)}`" + (f" — {detail}" if detail else ""))
    if not hitl_enqueued:
        lines.append("\nℹ️ התוכנית מוצגת במצב תצוגה מקדימה (`pending_hitl`).")
    return "\n".join(lines)


async def _handle_plan(chat_id: str, goal: str, role: Role, requested_by: str, tenant_id: str, sender: Any, mcp_caller: Callable[..., Any] | None, hitl_enqueuer: pc_actions.HitlEnqueuer | None) -> dict[str, Any]:
    if not goal:
        return await _fail(sender, chat_id, "⚠️ שימוש: `/autopilot plan <מטרה>`", "plan", 400, "MISSING_GOAL")
    try:
        res = await _invoke_mcp("plan", mcp_caller=mcp_caller, goal=goal, tenant_id=tenant_id, caller_role=role.value)
        if res is None:
            from services.ops_agent_service.pc_autopilot_planner import plan_desktop_task
            res = _as_dict(plan_desktop_task(goal=goal, tenant_id=tenant_id))
    except Exception:
        logger.warning("Autopilot plan request failed")
        return await _fail(sender, chat_id, "⚠️ שירות תכנון ה-Autopilot אינו זמין כרגע. נסה שוב בעוד רגע.", "plan", 502, "UPSTREAM_ERROR")
    if res.get("ok") is False:
        return await _fail(sender, chat_id, "⛔ התוכנית נחסמה ע\"י מדיניות הבטיחות של Autopilot.", "plan", int(res.get("status_code") or 400), str(res.get("error_code") or "PLAN_BLOCKED"))
    plan = _as_dict(res.get("plan")) if isinstance(res.get("plan"), dict) else res
    plan_id = _clean(plan.get("plan_id") or f"plan_{uuid4().hex[:8]}", 64)
    action_id, hitl_enqueued = plan_id, False
    live_enabled = os.getenv("PC_AUTOPILOT_LIVE_ENABLED", "false").strip().lower() in ("1", "true", "yes")
    preview_txt = _clean(plan.get("dry_run_preview") or f"Autopilot plan {plan_id}: {_clean(goal, 120)}", 240)
    win_title = _clean(plan.get("window_title") or plan.get("target_window") or "", 120)
    hitl_body = {
        "agent_name": "PCComputerUseAutopilotAgent", "action_type": AUTOPILOT_APPROVAL_ACTION,
        "summary": f"CRITICAL: הרצת תוכנית Autopilot ({plan_id})", "tenant_id": tenant_id,
        "risk_level": "CRITICAL", "auto_approve": False, "ttl_seconds": 600,
        "payload": {
            "plan_id": plan_id, "goal": _clean(goal, 200), "tenant_id": tenant_id,
            "role": role.value, "dry_run_preview": preview_txt, "window_title": win_title,
            "steps": list(plan.get("steps") or []), "dry_run": not live_enabled, "requested_by": requested_by,
            "rollback_plan": "Trigger /autopilot abort (PC Bridge Kill Switch) and Ctrl+Z in target window.",
        },
    }
    if hitl_enqueuer is not None or mcp_caller is None:
        try:
            enq = await (hitl_enqueuer(hitl_body) if hitl_enqueuer else pc_actions._enqueue_hitl(hitl_body))
            action_id, hitl_enqueued = _clean(enq.get("action_id") or plan_id, 64), True
        except Exception:
            logger.warning("Autopilot HITL enqueue failed")
            if hitl_enqueuer is not None:
                return await _fail(sender, chat_id, "⚠️ לא ניתן להגיש את התוכנית לאישור HITL כרגע. נסה שוב בעוד רגע.", "plan", 502, "HITL_ERROR")
    card = _format_plan_card(plan, action_id, hitl_enqueued)
    kb = build_telegram_payload(chat_id=chat_id, text=card, action_id=action_id, include_edit=False).get("reply_markup")
    await sender(chat_id, card, reply_markup=kb)
    return {"ok": True, "status_code": 202, "source": "telegram", "type": "autopilot_plan", "plan_id": plan_id, "action_id": action_id, "dry_run": True, "executed": False, "hitl_required": True, "allow_auto_approve": False, "approval_action": AUTOPILOT_APPROVAL_ACTION, "risk_level": "CRITICAL", "hitl_enqueued": hitl_enqueued, "reply_markup": kb}


async def _handle_status(chat_id: str, raw_plan_id: str, role: Role, tenant_id: str, sender: Any, mcp_caller: Callable[..., Any] | None) -> dict[str, Any]:
    plan_id = raw_plan_id.strip().split()[0] if raw_plan_id.strip() else ""
    if not plan_id:
        return await _fail(sender, chat_id, "⚠️ שימוש: `/autopilot status <plan_id>`", "status", 400, "MISSING_PLAN_ID")
    try:
        res = await _invoke_mcp("status", mcp_caller=mcp_caller, plan_id=plan_id, tenant_id=tenant_id, caller_role=role.value)
        if res is None:
            from services.ops_agent_service.pc_autopilot_planner import get_autopilot_plan
            found = get_autopilot_plan(plan_id, tenant_id=tenant_id)
            res = _as_dict(found) if found is not None else {"ok": False, "status_code": 404}
    except Exception:
        logger.warning("Autopilot status lookup failed")
        return await _fail(sender, chat_id, "⚠️ לא ניתן לשלוף את סטטוס התוכנית כרגע. נסה שוב בעוד רגע.", "status", 502, "UPSTREAM_ERROR")
    if res.get("ok") is False or not res:
        return await _fail(sender, chat_id, f"ℹ️ לא נמצאה תוכנית Autopilot עם המזהה `{_clean(plan_id, 64)}`.", "status", int(res.get("status_code") or 404), "NOT_FOUND")
    plan = _as_dict(res.get("plan")) if isinstance(res.get("plan"), dict) else res
    deny_ok = bool(plan.get("deny_list_compliant", not bool(plan.get("blocked", False))))
    await sender(chat_id, f"📋 **סטטוס תוכנית Autopilot (`{_clean(plan.get('plan_id') or plan_id, 64)}`)**\n• סטטוס: `{_clean(plan.get('status') or 'planned', 32)}` | צעדים: `{len(plan.get('steps') or [])}`\n• מצב HITL/Audit: `{_clean(plan.get('hitl_status') or 'pending_approval', 32)}` (`{AUTOPILOT_APPROVAL_ACTION}` / `CRITICAL`)\n• תאימות Deny-List: `{'✅ תקין' if deny_ok else '⛔ נחסם'}` | בוצע: `{bool(plan.get('executed', False))}`")
    return {"ok": True, "source": "telegram", "type": "autopilot_status", "plan_id": plan_id, "status": plan.get("status", "planned"), "deny_list_compliant": deny_ok}


async def _handle_abort(chat_id: str, reason: str, role: Role, requested_by: str, tenant_id: str, sender: Any, bridge_client: PCBridgeClientProtocol | None, event_bus: Any | None, mcp_caller: Callable[..., Any] | None) -> dict[str, Any]:
    if role is not Role.ADMIN:
        return await _fail(sender, chat_id, "⛔ גישה נדחתה (403): הפקודה `/autopilot abort` מותרת לתפקיד `admin` בלבד.", "abort", 403, "FORBIDDEN")
    safe_reason = _clean(reason, 120) or "Emergency /autopilot abort via Telegram"
    try:
        kill_res = await pc_commands._resolve_pc_client(bridge_client).kill(reason=safe_reason, triggered_by=requested_by)
        if mcp_caller is not None:
            await _invoke_mcp("abort", mcp_caller=mcp_caller, reason=safe_reason, tenant_id=tenant_id, caller_role=role.value)
    except Exception:
        logger.warning("Autopilot abort Kill Switch failed")
        return await _fail(sender, chat_id, "⚠️ הפעלת ה-Kill Switch נכשלה. נא לנתק את ה-Local PC Bridge מקומית.", "abort", 502, "KILL_SWITCH_ERROR")
    published = await pc_commands._publish_kill_event(event_bus, requested_by=requested_by, tenant_id=tenant_id, reason=safe_reason, bridge_response=kill_res)
    await sender(chat_id, f"🛑 **Kill Switch הופעל — ביצוע Autopilot נעצר מיידית!**\n• מופעל ע\"י: `{_clean(requested_by, 48)}` | אירוע `{TOPIC_PC_BRIDGE_KILLED}`: `{'פורסם' if published else 'אופליין'}`")
    return {"ok": True, "source": "telegram", "type": "autopilot_abort", "killed": True, "event_published": published, "topic": TOPIC_PC_BRIDGE_KILLED}


async def handle_autopilot_command(
    chat_id: str, raw_args: str = "", *, user_role: str | Role = Role.VIEWER, user_id: int | str | None = None,
    requested_by: str = "telegram_user", tenant_id: str = "default", bridge_client: PCBridgeClientProtocol | None = None,
    hitl_enqueuer: pc_actions.HitlEnqueuer | None = None, mcp_caller: Callable[..., Any] | None = None,
    event_bus: Any | None = None, send_fn: Any | None = None,
) -> dict[str, Any]:
    """Dispatch Telegram `/autopilot plan|status|abort` with HITL CRITICAL preview and Kill Switch."""
    sender = send_fn or resolve_hook("_telegram_send_safe", _telegram_send_safe)
    role = pc_actions.resolve_pc_admin_role(user_role, chat_id=chat_id, user_id=user_id)
    sub_tok, _, tail = (raw_args or "").strip().partition(" ")
    sub = sub_tok.lower()
    if sub == "plan":
        return await _handle_plan(chat_id, tail.strip(), role, requested_by, tenant_id, sender, mcp_caller, hitl_enqueuer)
    if sub == "status":
        return await _handle_status(chat_id, tail, role, tenant_id, sender, mcp_caller)
    if sub == "abort":
        return await _handle_abort(chat_id, tail.strip(), role, requested_by, tenant_id, sender, bridge_client, event_bus, mcp_caller)
    return await _fail(sender, chat_id, f"ℹ️ שימוש:\n{AUTOPILOT_HELP_LINE}", "help", 400, "INVALID_SUBCOMMAND")


__all__ = ["AUTOPILOT_APPROVAL_ACTION", "AUTOPILOT_COMMANDS", "AUTOPILOT_HELP_LINE", "handle_autopilot_command"]
