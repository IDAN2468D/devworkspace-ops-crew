"""Phase 34B: Telegram `/career` command handlers (match, interview, track, list)."""

from __future__ import annotations

import logging
from typing import Any

from services.notification_service.services.dispatcher import resolve_hook
from services.notification_service.services.telegram_client import _telegram_send_safe
from services.ops_agent_service.career_coach import (
    generate_interview_drill,
    list_applications,
    match_job_description,
    track_application,
)
from shared.schemas_phase34_career import ApplicationStatus

logger = logging.getLogger(__name__)
CAREER_HELP_LINE = "- `/career [match <תיאור> | interview [נושא] | track <חברה> | <תפקיד> | <סטטוס> | list]` — מאמן קריירה וראיונות"
_VALID_STATUSES: frozenset[str] = frozenset({"saved", "applied", "interview", "offer", "rejected"})
_WRITE_ROLES: frozenset[str] = frozenset({"developer", "admin"})


def _parse_track_args(tail: str) -> tuple[str, str, ApplicationStatus] | None:
    if "|" in tail:
        parts = [p.strip() for p in tail.split("|")]
        if len(parts) < 2 or not parts[0] or not parts[1]:
            return None
        raw_st = parts[2].lower() if len(parts) >= 3 and parts[2] else "saved"
        st: ApplicationStatus = raw_st if raw_st in _VALID_STATUSES else "saved"  # type: ignore[assignment]
        return parts[0], parts[1], st
    tokens = tail.split()
    if len(tokens) < 2:
        return None
    if len(tokens) >= 3 and tokens[-1].lower() in _VALID_STATUSES:
        return tokens[0], " ".join(tokens[1:-1]), tokens[-1].lower()  # type: ignore[return-value]
    return tokens[0], " ".join(tokens[1:]), "saved"


async def handle_career_command(
    chat_id: str,
    raw_args: str = "",
    *,
    tenant_id: str = "default",
    user_role: str = "viewer",
    send_fn: Any | None = None,
) -> dict[str, Any]:
    """Dispatch `/career match|interview|track|list` safely with RTL Hebrew cards."""
    sender = send_fn or resolve_hook("_telegram_send_safe", _telegram_send_safe)
    role = (user_role or "viewer").strip().lower()
    text = (raw_args or "").strip()
    if not text:
        await sender(chat_id, f"ℹ️ שימוש:\n{CAREER_HELP_LINE}")
        return {"ok": True, "source": "telegram", "type": "career_help", "read_only": True}
    sub_tok, _, rest = text.partition(" ")
    sub, tail = sub_tok.lower(), rest.strip()
    try:
        if sub == "match":
            if not tail:
                await sender(chat_id, "⚠️ שימוש: `/career match <תיאור משרה או מיומנויות>`")
                return {"ok": False, "source": "telegram", "type": "career_invalid", "status_code": 400}
            report = match_job_description(tail, tenant_id=tenant_id)
            matched = ", ".join(report.matched_skills) or "אין התאמה ישירה"
            missing = ", ".join(report.missing_skills) or "אין פערים מזוהים"
            bullets = "\n".join(f"• {b}" for b in report.tailored_cv_bullets)
            msg = (
                f"🎯 **התאמה למשרה — `{report.fit_score}/100`**\n"
                f"• **נקודות חוזק:** {matched}\n"
                f"• **פערים להשלמה:** {missing}\n"
                f"\n**בולטים מוצעים לקו״ח (ללא המצאה):**\n{bullets}"
            )
            await sender(chat_id, msg)
            return {"ok": True, "source": "telegram", "type": "career_match", "read_only": True, "report": report.model_dump(mode="json")}
        if sub == "interview":
            drill = generate_interview_drill(topic=tail or "system_design")
            rubric = "\n".join(f"• {r}" for r in drill.rubric_points)
            hints = "\n".join(f"💡 {h}" for h in drill.hints_he)
            msg = (
                f"🧠 **סימולציית ראיון (`{drill.topic}` / `{drill.difficulty}`)**\n"
                f"\n**שאלה:**\n{drill.question}\n"
                f"\n**מחוון בדיקה:**\n{rubric}\n"
                f"\n{hints}"
            )
            await sender(chat_id, msg)
            return {"ok": True, "source": "telegram", "type": "career_interview", "read_only": True, "drill": drill.model_dump(mode="json")}
        if sub == "track":
            if role not in _WRITE_ROLES:
                await sender(chat_id, "⛔ שמירת מועמדות מחייבת הרשאת developer או admin.")
                return {"ok": False, "source": "telegram", "type": "career_forbidden", "status_code": 403}
            parsed = _parse_track_args(tail)
            if not parsed:
                await sender(chat_id, "⚠️ שימוש: `/career track <חברה> | <תפקיד> | <סטטוס>`")
                return {"ok": False, "source": "telegram", "type": "career_invalid", "status_code": 400}
            company, role_name, st = parsed
            rec = track_application(company=company, role=role_name, status=st, tenant_id=tenant_id)
            await sender(chat_id, f"✅ נשמרה מועמדות `{rec.app_id}`: **{rec.company}** — {rec.role} (`{rec.status}`, tenant=`{rec.tenant_id}`).")
            return {"ok": True, "source": "telegram", "type": "career_track", "application": rec.model_dump(mode="json")}
        if sub == "list":
            rows = list_applications(tenant_id=tenant_id)
            if not rows:
                await sender(chat_id, "📭 אין עדיין מועמדויות שמורות במעקב.")
            else:
                lines = [f"• **{r.company}** — {r.role} (`{r.status}`) | `{r.updated_at[:10]}`" for r in rows]
                await sender(chat_id, "📋 **רשימת מועמדויות במעקב:**\n" + "\n".join(lines))
            return {"ok": True, "source": "telegram", "type": "career_list", "read_only": True, "applications": [r.model_dump(mode="json") for r in rows]}
        await sender(chat_id, f"⚠️ תת-פקודה לא מוכרת `{sub}`.\n{CAREER_HELP_LINE}")
        return {"ok": False, "source": "telegram", "type": "career_invalid", "status_code": 400}
    except Exception as exc:
        logger.warning("Telegram /career command failed (%s): %s", sub, exc)
        await sender(chat_id, f"⚠️ שירות מאמן הקריירה אינו זמין כרגע (`{type(exc).__name__}`). נסה שוב בעוד רגע.")
        return {"ok": False, "source": "telegram", "type": "career_error", "status_code": 503}


__all__ = ["CAREER_HELP_LINE", "handle_career_command"]
