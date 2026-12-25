"""Phase 34A: Telegram `/contract` command handler (RTL risk scorecard + legal disclaimer)."""

from __future__ import annotations

import logging
from typing import Any

from services.notification_service.services.dispatcher import resolve_hook
from services.notification_service.services.telegram_client import _telegram_send_safe
from services.ops_agent_service.contract_analyzer import (
    LEGAL_DISCLAIMER_HE,
    audit_contract_text,
    extract_contract_deadlines,
)
from shared.schemas_phase34_contract import ContractAuditReport

logger = logging.getLogger(__name__)
CONTRACT_HELP_LINE = "- `/contract [<טקסט> | deadlines <טקסט>]` — סקירת סיכונים בחוזים והצעות ניסוח חלופי"

_LEVEL_EMOJI: dict[str, str] = {
    "critical": "🚨",
    "high": "🔴",
    "medium": "🟡",
    "low": "🟢",
}


def format_contract_report_he(report: ContractAuditReport) -> str:
    """Render an RTL-friendly Hebrew Telegram scorecard with mandatory disclaimer."""
    emoji = _LEVEL_EMOJI.get(report.risk_level, "📋")
    lines = [
        f"{emoji} **סקירת חוזה — {report.contract_title}**",
        f"• **ציון סיכון:** `{report.risk_score}/100` (`{report.risk_level}`)",
    ]
    if report.findings:
        lines.append("\n**סעיפים בעייתיים שזוהו:**")
        for idx, item in enumerate(report.findings, 1):
            lines.append(f"{idx}. **{item.title_he}** (`{item.severity}`)")
            lines.append(f"   • סיכון: {item.risk_explanation_he}")
            lines.append(f"   • ניסוח חלופי: {item.suggested_counter_he}")
    else:
        lines.append("\n✅ לא זוהו סעיפים חריגים בכללי הסיכון המובנים.")
    if report.renewal_deadlines:
        joined = ", ".join(f"`{d}`" for d in report.renewal_deadlines[:6])
        lines.append(f"\n📅 **מועדים / התראות שזוהו:** {joined}")
    lines.append(f"\n_{LEGAL_DISCLAIMER_HE}_")
    return "\n".join(lines)


async def handle_contract_command(
    chat_id: str,
    raw_args: str = "",
    *,
    tenant_id: str = "default",
    send_fn: Any | None = None,
) -> dict[str, Any]:
    """Dispatch `/contract <text>` and `/contract deadlines <text>` safely."""
    sender = send_fn or resolve_hook("_telegram_send_safe", _telegram_send_safe)
    text = (raw_args or "").strip()
    if not text:
        await sender(chat_id, f"ℹ️ שימוש:\n{CONTRACT_HELP_LINE}\n_{LEGAL_DISCLAIMER_HE}_")
        return {"ok": True, "source": "telegram", "type": "contract_help", "read_only": True}
    try:
        sub_tok, _, rest = text.partition(" ")
        if sub_tok.lower() == "deadlines":
            target = rest.strip()
            if not target:
                await sender(chat_id, f"⚠️ שימוש: `/contract deadlines <טקסט חוזה>`\n_{LEGAL_DISCLAIMER_HE}_")
                return {"ok": False, "source": "telegram", "type": "contract_invalid", "status_code": 400}
            deadlines = extract_contract_deadlines(target)
            body = ", ".join(f"`{d}`" for d in deadlines) if deadlines else "לא זוהו תאריכים או תקופות הודעה מוקדמת."
            await sender(chat_id, f"📅 **מועדי חידוש / ביטול:**\n{body}\n\n_{LEGAL_DISCLAIMER_HE}_")
            return {"ok": True, "source": "telegram", "type": "contract_deadlines", "deadlines": deadlines, "read_only": True}
        report = audit_contract_text(text, contract_title="חוזה שנשלח בטלגרם", tenant_id=tenant_id)
        await sender(chat_id, format_contract_report_he(report))
        return {"ok": True, "source": "telegram", "type": "contract_audit", "read_only": True, "report": report.model_dump(mode="json")}
    except Exception as exc:
        logger.warning("Telegram /contract command failed: %s", exc)
        await sender(chat_id, f"⚠️ שירות ניתוח החוזים אינו זמין כרגע (`{type(exc).__name__}`). נסה שוב בעוד רגע.")
        return {"ok": False, "source": "telegram", "type": "contract_error", "status_code": 503}


__all__ = ["CONTRACT_HELP_LINE", "format_contract_report_he", "handle_contract_command"]
