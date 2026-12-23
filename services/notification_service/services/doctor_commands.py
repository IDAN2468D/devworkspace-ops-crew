"""Telegram `/doctor [all|ports|env|bridge]` command handler (Read-Only)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from services.local_pc_bridge.dev_doctor_router import collect_doctor_report
from services.notification_service.services.dispatcher import resolve_hook
from services.notification_service.services.telegram_client import _telegram_send_safe
from shared.schemas_dev_doctor import DoctorScope

DOCTOR_HELP_LINE = "- `/doctor [all | ports | env | bridge]` — אבחון סביבת פיתוח מקומית ללא חשיפת סודות"
_VALID_SCOPES: frozenset[str] = frozenset({"all", "ports", "env", "bridge"})
_ICON = {"pass": "✅", "warn": "⚠️", "fail": "❌"}


async def handle_doctor_command(
    chat_id: str,
    raw_args: str = "",
    *,
    repo_root: Path | None = None,
    send_fn: Any | None = None,
) -> dict[str, Any]:
    """Render a sanitized Local Dev Environment Doctor report to Telegram."""
    sender = send_fn or resolve_hook("_telegram_send_safe", _telegram_send_safe)
    scope_tok = (raw_args or "all").strip().lower().split()[0] if (raw_args or "").strip() else "all"
    if scope_tok not in _VALID_SCOPES:
        await sender(chat_id, f"⚠️ היקף לא מוכר `{scope_tok}`. מותר: `all`, `ports`, `env`, `bridge`.")
        return {"ok": False, "status_code": 400, "source": "telegram", "type": "doctor_invalid_scope", "error": "invalid_scope"}
    scope: DoctorScope = scope_tok  # type: ignore[assignment]
    report = collect_doctor_report(scope=scope, repo_root=repo_root)
    lines = [f"🩺 **Dev Env Doctor (`{scope}`):** {_ICON[report.overall_status]} `{report.overall_status.upper()}`"]
    for chk in report.checks[:10]:
        lines.append(f"• {_ICON[chk.status]} `{chk.name}` — {chk.detail}")
    if report.missing_keys:
        lines.append(f"• מפתחות חסרים (שמות בלבד): {', '.join(f'`{k}`' for k in report.missing_keys[:8])}")
    if report.remediation_suggestions:
        lines.append(f"• הצעות תיקון ממתינות ל-HITL: `{len(report.remediation_suggestions)}` (`auto_executed=False`)")
    await sender(chat_id, "\n".join(lines))
    return {"ok": True, "source": "telegram", "type": "doctor_report", "report": report.model_dump(mode="json")}
