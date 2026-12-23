"""Telegram `/pr review <ref>` command handler (Read-Only, auto_merge=False)."""

from __future__ import annotations

from typing import Any

from services.notification_service.services.dispatcher import resolve_hook
from services.notification_service.services.telegram_client import _telegram_send_safe
from services.scheduler_service.pr_drift_autofix import evaluate_pr_webhook_autofix
from services.scheduler_service.pr_drift_reviewer import evaluate_pr_drift
from shared.schemas_pr_review import PRDriftReviewReport

PR_HELP_LINE = "- `/pr [review <ref> | autofix <num>] [files...]` — ביקורת OpenSpec drift והצעת תיקון HITL"

_VERDICT_ICONS = {
    "approve": "✅",
    "needs_changes": "⚠️",
    "blocked_policy": "⛔",
}


def format_pr_review_he(report: PRDriftReviewReport) -> str:
    """Format PRDriftReviewReport into a concise Hebrew RTL Telegram summary."""
    icon = _VERDICT_ICONS.get(report.verdict, "•")
    lines = [
        f"{icon} **ביקורת PR `{report.pr_ref or 'local'}` — `{report.verdict}`**",
        f"• {report.summary_he}",
    ]
    for f in report.findings[:5]:
        loc = f" (`{f.file_path}`)" if f.file_path else ""
        lines.append(f"• [{f.severity}] `{f.rule}`{loc}: {f.detail}")
    lines.append("🔒 `auto_merge: false` — לא בוצע מיזוג או תגובה ב-GitHub.")
    return "\n".join(lines)


async def handle_pr_command(
    chat_id: str,
    raw_args: str = "",
    *,
    send_fn: Any | None = None,
) -> dict[str, Any]:
    """Handle `/pr review <ref> [comma-or-space-separated files]` (Read-Only)."""
    sender = send_fn or resolve_hook("_telegram_send_safe", _telegram_send_safe)
    sub_tok, _, rest = (raw_args or "").strip().partition(" ")
    sub = sub_tok.strip().lower()
    if sub == "autofix":
        num_tok, _, files_raw = rest.strip().partition(" ")
        digits = num_tok.strip().lstrip("#")
        if not digits.isdigit():
            await sender(chat_id, "⚠️ שימוש: `/pr autofix <pr_number> [files...]`")
            return {"ok": False, "status_code": 400, "source": "telegram", "type": "pr_autofix", "error": "invalid_pr_number"}
        pr_num = int(digits)
        files = [f.strip() for f in files_raw.replace(",", " ").split() if f.strip()]
        suggestion = evaluate_pr_webhook_autofix(
            pr_number=pr_num, changed_files=files, dry_run=True, post_comment=True, run_drift_check=bool(files),
        )
        msg = (
            f"🛠️ **הצעת Autofix ל-PR #{pr_num} — `{suggestion.verdict}`**\n"
            f"• זוהה Drift: `{'כן' if suggestion.has_drift else 'לא'}` ({suggestion.findings_count} ממצאים)\n"
            "• פרסום ה-comment ל-GitHub או עדכון `spec.md` מחייבים אישור **HITL**."
        )
        await sender(chat_id, msg)
        return {"ok": True, "source": "telegram", "type": "pr_autofix", "suggestion": suggestion.model_dump(mode="json")}
    if sub != "review":
        await sender(chat_id, f"🔍 שימוש:\n{PR_HELP_LINE}")
        return {"ok": False, "status_code": 400, "source": "telegram", "type": "pr_help", "error": "unknown_subcommand"}

    pr_ref_tok, _, files_raw = rest.strip().partition(" ")
    pr_ref = pr_ref_tok.strip() or "local"
    files = [f.strip() for f in files_raw.replace(",", " ").split() if f.strip()]
    report = evaluate_pr_drift(changed_files=files, pr_ref=pr_ref, run_drift_check=bool(files))
    await sender(chat_id, format_pr_review_he(report))
    return {"ok": True, "source": "telegram", "type": "pr_review", "report": report.model_dump(mode="json")}
