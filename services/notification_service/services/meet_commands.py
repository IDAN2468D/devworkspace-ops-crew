"""Phase 35E: Telegram `/meet` command handlers (summarize, actions, followup)."""

from __future__ import annotations

import logging
import re
from typing import Any

from services.notification_service.services.dispatcher import resolve_hook
from services.notification_service.services.telegram_client import _telegram_send_safe
from shared.schemas_phase35_meeting import MeetingActionItem, MeetingSummaryRecord
from shared.schemas_phase35_subs import mask_pan
from shared.schemas_phase35_vehicle import mask_israeli_id, mask_license_plate

logger = logging.getLogger(__name__)
MEET_HELP_LINE = "- `/meet [summarize <תמליל> | actions <תמליל> | followup <מזהה_פגישה>]` — חילוץ החלטות ומשימות מפגישות"
_WRITE_ROLES: frozenset[str] = frozenset({"developer", "admin"})
_HITL_ACTION = "meeting_followup_bundle"
_INJECTION_RE = re.compile(r"ignore\s+previous\s+instructions|system\s*prompt|override\s+policy", re.IGNORECASE)
_DECISION_RE = re.compile(r"הוחלט|החלטה|decided|decision:", re.IGNORECASE)
_DUE_RE = re.compile(r"(?:עד|by)\s+([^\n|,;.]{2,30})", re.IGNORECASE)
_OWNER_COLON_RE = re.compile(r"^([^\s:]{2,24}):\s*(.+)$")
_OWNER_HE_VERB_RE = re.compile(r"^([א-תA-Za-z]{2,20})\s+(?:י|ת)(?:שלח|בצע|י?פרוס|כין|עדכן|בדוק)\s+(.+)$")


def _mask(text: str) -> str:
    return mask_pan(mask_israeli_id(mask_license_plate(text or "")))


def _call_backend(action: str, tenant_id: str, **kwargs: Any) -> dict[str, Any] | None:
    try:
        from services.mcp_server_service.tools_meeting_autopilot import meeting_action_autopilot

        return meeting_action_autopilot(action=action, tenant_id=tenant_id, **kwargs)
    except Exception:
        return None


def _offline_analyze(transcript: str, tenant_id: str) -> dict[str, Any]:
    """Extract decisions, owners/tasks/deadlines, and flag prompt injections safely."""
    safe = _mask(transcript)
    injected = bool(_INJECTION_RE.search(safe))
    decisions: list[str] = []
    actions: list[MeetingActionItem] = []
    for raw in re.split(r"[|\n]+", safe):
        line = raw.strip()
        if not line or _INJECTION_RE.search(line):
            continue
        if _DECISION_RE.search(line):
            decisions.append(line)
            continue
        due_m = _DUE_RE.search(line)
        due = due_m.group(1).strip() if due_m else ""
        if m := _OWNER_COLON_RE.match(line):
            actions.append(MeetingActionItem(owner=m.group(1).strip(), task=m.group(2).strip(), due_date=due))
        elif m := _OWNER_HE_VERB_RE.match(line):
            actions.append(MeetingActionItem(owner=m.group(1).strip(), task=line, due_date=due))
    return MeetingSummaryRecord(
        meeting_id="mtg_local", tenant_id=tenant_id, title="סיכום פגישה מהיר",
        decisions=decisions, action_items=actions, risks=["זוהה ניסיון Prompt Injection שנוטרל"] if injected else [],
        injection_detected=injected, untrusted_source="meeting_transcript", read_only=True, executed=False,
        summary_he=f"חולצו {len(decisions)} החלטות ו-{len(actions)} משימות.",
    ).model_dump(mode="json")


def _fmt_summary(rec: dict[str, Any]) -> str:
    decisions = rec.get("decisions") or []
    actions = rec.get("action_items") or []
    lines = [f"📝 **סיכום פגישה (`{rec.get('meeting_id', 'mtg')}`)**"]
    if rec.get("injection_detected"):
        lines.append("⚠️ זוהה תוכן חשוד (Prompt Injection) — לא בוצעה שום פעולה חיצונית.")
    if decisions:
        lines.append("\n**החלטות:**")
        lines.extend(f"• {d}" for d in decisions[:6])
    if actions:
        lines.append("\n**משימות (בעלים → פעולה):**")
        for a in actions[:8]:
            due = f" (עד {a.get('due_date')})" if a.get("due_date") else ""
            lines.append(f"• **{a.get('owner')}**: {a.get('task')}{due}")
    if not decisions and not actions:
        lines.append("• לא זוהו החלטות או משימות מפורשות בטקסט.")
    return _mask("\n".join(lines))


async def handle_meet_command(
    chat_id: str, raw_args: str = "", *, tenant_id: str = "default",
    user_role: str = "viewer", send_fn: Any | None = None,
) -> dict[str, Any]:
    """Dispatch `/meet summarize|actions|followup` with injection safety and RTL cards."""
    sender = send_fn or resolve_hook("_telegram_send_safe", _telegram_send_safe)
    role = (user_role or "viewer").strip().lower()
    text = (raw_args or "").strip()
    if not text:
        await sender(chat_id, f"ℹ️ שימוש:\n{MEET_HELP_LINE}")
        return {"ok": True, "source": "telegram", "type": "meet_help", "read_only": True}
    sub_tok, _, rest = text.partition(" ")
    sub, tail = sub_tok.lower(), rest.strip()
    try:
        if sub in ("summarize", "actions"):
            if not tail:
                await sender(chat_id, f"⚠️ שימוש: `/meet {sub} <תמליל פגישה>`")
                return {"ok": False, "source": "telegram", "type": "meet_invalid", "status_code": 400}
            action_name = "summarize" if sub == "summarize" else "extract_actions"
            res = _call_backend(action_name, tenant_id, transcript=_mask(tail))
            rec = (res if isinstance(res, dict) and res.get("ok") else None) or _offline_analyze(tail, tenant_id)
            if sub == "actions":
                actions = rec.get("action_items") or []
                decisions = rec.get("decisions") or []
                lines = [f"✅ **משימות והחלטות שחולצו ({len(actions)} משימות, {len(decisions)} החלטות):**"]
                if rec.get("injection_detected"):
                    lines.append("⚠️ ניסיון Prompt Injection נוטרל (`executed=false`).")
                for a in actions[:8]:
                    due = f" (עד {a.get('due_date')})" if a.get("due_date") else ""
                    lines.append(f"• **{a.get('owner')}**: {a.get('task')}{due}")
                for d in decisions[:5]:
                    lines.append(f"• 📌 החלטה: {d}")
                await sender(chat_id, _mask("\n".join(lines)))
            else:
                await sender(chat_id, _fmt_summary(rec))
            return {"ok": True, "source": "telegram", "type": f"meet_{sub}", "read_only": True, "executed": False, "summary": rec}
        if sub == "followup":
            if role not in _WRITE_ROLES:
                await sender(chat_id, "⛔ הכנת חבילת פולו-אפ מחייבת הרשאת developer או admin.")
                return {"ok": False, "source": "telegram", "type": "meet_forbidden", "status_code": 403, "error_code": "FORBIDDEN"}
            if not tail:
                await sender(chat_id, "⚠️ שימוש: `/meet followup <מזהה פגישה>`")
                return {"ok": False, "source": "telegram", "type": "meet_invalid", "status_code": 400}
            meeting_id = _mask(tail.split()[0])
            _call_backend("propose_followup_bundle", tenant_id, meeting_id=meeting_id)
            await sender(chat_id, f"🛡️ **חבילת פולו-אפ לפגישה `{meeting_id}` ממתינה לאישור HITL**\n• מדיניות: `{_HITL_ACTION}` | סיכון: `MEDIUM` | auto_approve: `false`")
            return {"ok": True, "source": "telegram", "type": "meet_followup_draft", "meeting_id": meeting_id, "approval_action": _HITL_ACTION, "hitl_required": True, "executed": False, "allow_auto_approve": False}
        await sender(chat_id, f"⚠️ תת-פקודה לא מוכרת `{sub}`.\n{MEET_HELP_LINE}")
        return {"ok": False, "source": "telegram", "type": "meet_invalid", "status_code": 400}
    except Exception as exc:
        logger.warning("Telegram /meet command failed (%s): %s", sub, exc)
        await sender(chat_id, f"⚠️ שירות סיכום הפגישות אינו זמין כרגע (`{type(exc).__name__}`). נסה שוב בעוד רגע.")
        return {"ok": False, "source": "telegram", "type": "meet_error", "status_code": 503}


__all__ = ["MEET_HELP_LINE", "handle_meet_command"]
