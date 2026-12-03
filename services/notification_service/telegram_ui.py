"""Modern Hebrew-friendly Telegram HTML formatter and structured message cards."""

from __future__ import annotations

import html
import re
from typing import Any

DIVIDER = "───────────────"

_FENCED_CODE_RE = re.compile(r"```(?:[a-zA-Z0-9_+-]+)?\n?(.*?)```", re.DOTALL)
_INLINE_CODE_RE = re.compile(r"`([^`\n]+)`")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^\s)]+)\)")
_BOLD_DOUBLE_RE = re.compile(r"\*\*(.+?)\*\*")
_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s+(.+)$")
_BULLET_RE = re.compile(r"^\s*[-*]\s+(.+)$")
_HR_RE = re.compile(r"^\s*(?:---+|\*\*\*+)\s*$")
_QUOTE_RE = re.compile(r"^\s*>\s?(.*)$")


def markdown_to_telegram_html(text: str) -> str:
    """Convert Markdown (headings, bold, code, links, lists, blockquotes) into clean Telegram HTML."""
    placeholders: dict[str, str] = {}

    def _stash(rendered: str) -> str:
        token = f"@@TGPH{len(placeholders)}@@"
        placeholders[token] = rendered
        return token

    def _replace_fenced(match: re.Match[str]) -> str:
        code = html.escape(match.group(1).strip("\n"), quote=False)
        return _stash(f"<pre><code>{code}</code></pre>")

    def _replace_inline_code(match: re.Match[str]) -> str:
        code = html.escape(match.group(1), quote=False)
        return _stash(f"<code>{code}</code>")

    def _replace_link(match: re.Match[str]) -> str:
        label = html.escape(match.group(1), quote=False)
        url = html.escape(match.group(2), quote=True)
        return _stash(f'<a href="{url}">{label}</a>')

    working = _FENCED_CODE_RE.sub(_replace_fenced, text)
    working = _INLINE_CODE_RE.sub(_replace_inline_code, working)
    working = _MD_LINK_RE.sub(_replace_link, working)

    out_lines: list[str] = []
    quote_buf: list[str] = []

    def _flush_quote() -> None:
        if quote_buf:
            out_lines.append("<blockquote>" + "\n".join(quote_buf) + "</blockquote>")
            quote_buf.clear()

    for raw_line in working.splitlines():
        if _HR_RE.match(raw_line):
            _flush_quote()
            out_lines.append(DIVIDER)
            continue

        q_match = _QUOTE_RE.match(raw_line)
        if q_match:
            q_escaped = _BOLD_DOUBLE_RE.sub(r"<b>\1</b>", html.escape(q_match.group(1), quote=False))
            quote_buf.append(q_escaped)
            continue
        _flush_quote()

        h_match = _HEADING_RE.match(raw_line)
        if h_match:
            title = _BOLD_DOUBLE_RE.sub(r"\1", html.escape(h_match.group(1).strip(), quote=False))
            out_lines.append(f"\n<b>🔹 {title}</b>")
            continue

        b_match = _BULLET_RE.match(raw_line)
        if b_match:
            item = _BOLD_DOUBLE_RE.sub(r"<b>\1</b>", html.escape(b_match.group(1), quote=False))
            out_lines.append(f"▫️ {item}")
            continue

        escaped = html.escape(raw_line, quote=False)
        escaped = _BOLD_DOUBLE_RE.sub(r"<b>\1</b>", escaped)
        out_lines.append(escaped)

    _flush_quote()
    result = "\n".join(out_lines).strip()
    for token, rendered in placeholders.items():
        result = result.replace(token, rendered)
    return result


def format_help_card(auto_execute: bool) -> str:
    mode_badge = "⚡ אוטומטי מלא (Auto-Execute)" if auto_execute else "🔒 אישור ידני בלחיצה (HITL)"
    return (
        "🤖 **DevWorkspace Ops Crew**\n"
        f"{DIVIDER}\n"
        f"⚙️ **מצב עבודה:** `{mode_badge}`\n\n"
        "🚀 **פשוט כתוב מה צריך — הסוכנים מטפלים בהכל:**\n"
        "- \"מה יש לי היום ביומן?\"\n"
        "- \"תבדוק מיילים דחופים ותכין טיוטת תשובה\"\n"
        "- \"תקבע לי פגישה מחר ב-10:00 בשם סנכרון צוות\"\n"
        "- \"תסקור את PR #17 ותסכם לי\"\n\n"
        "🧭 **פקודות זמינות:**\n"
        "- `/task <משימה>` — הרצה מיידית\n"
        "- `/pending` — פעולות שממתינות לאישור\n"
        "- `/jobs` — רשימת משימות מתוזמנות\n"
        "- `/schedule <זמן> <משימה>` — יצירת תזמון (`08:30` / `60m` / `Cron`)\n"
        "- `/trigger <job_id>` | `/deletejob <job_id>` — הפעלה / מחיקה\n"
        "- `/avatar` — אוואטר מדבר חי (Simli)\n"
        "- `/voice` | `/email` — הפעלה/כיבוי קול ומיילים\n"
        "- `/clear` — איפוס זיכרון השיחה"
    )


def format_task_result_card(supervisor_output: str, executed_block: str = "") -> str:
    return f"✨ **תוצאת המשימה**\n{DIVIDER}\n\n{supervisor_output.strip()}{executed_block}"


def format_dry_run_preview(dry_run_preview: str | dict[str, Any] | None) -> str:
    """Format a HITL dry_run_preview string or dict into readable Markdown lines."""
    if not dry_run_preview:
        return ""
    if isinstance(dry_run_preview, str):
        cleaned = dry_run_preview.strip()
        return cleaned[:800] if cleaned else ""
    if isinstance(dry_run_preview, dict):
        lines: list[str] = []
        for key, val in dry_run_preview.items():
            if val is None or val == "":
                continue
            label = str(key).replace("_", " ").strip()
            rendered = str(val).strip()
            if "\n" in rendered:
                lines.append(f"- **{label}:**\n```\n{rendered[:500]}\n```")
            else:
                lines.append(f"- **{label}:** `{rendered[:250]}`")
        return "\n".join(lines)[:900]
    return str(dry_run_preview)[:800]


def format_hitl_card(
    action_id: str,
    agent_name: str,
    action_type: str,
    summary: str,
    dry_run_preview: str | dict[str, Any] | None = None,
) -> str:
    preview_block = ""
    rendered_preview = format_dry_run_preview(dry_run_preview)
    if rendered_preview:
        preview_block = f"\n\n🔍 **תצוגה מקדימה (Dry-Run):**\n{rendered_preview}"
    return (
        "🛡️ **פעולה ממתינה לאישור (HITL)**\n"
        f"{DIVIDER}\n"
        f"🆔 **מזהה:** `{action_id}`\n"
        f"🤖 **סוכן:** `{agent_name}`\n"
        f"⚙️ **סוג:** `{action_type}`\n\n"
        f"> {summary}"
        f"{preview_block}\n\n"
        "💡 השב להודעה כדי לערוך, או בחר פעולה למטה:"
    )


def format_scheduler_card(name: str, job_id: str, job_type: str, status: str, output: str = "") -> str:
    badge = "🟢 הצליח" if status == "succeeded" else ("🔴 נכשל" if status == "failed" else f"⚪ {status}")
    body = (
        "⏰ **עדכון משימה מתוזמנת**\n"
        f"{DIVIDER}\n"
        f"📌 **משימה:** {name} (`{job_id}`)\n"
        f"⚙️ **סוג:** `{job_type}`\n"
        f"📊 **סטטוס:** {badge}"
    )
    if output.strip():
        body += f"\n\n{output.strip()[:500]}"
    return body


def format_jobs_list_card(jobs: list[dict[str, Any]]) -> str:
    lines = [f"⏰ **משימות מתוזמנות ({len(jobs)})**", DIVIDER]
    for job in jobs:
        jid = job.get("job_id", "")
        name = job.get("name", jid)
        enabled = job.get("enabled", True)
        state = "🟢 פעיל" if enabled else "⏸️ מושהה"
        cron = job.get("cron_expression")
        sched = f"`{cron}`" if cron else f"כל {job.get('interval_minutes')} דק'"
        status = job.get("last_status") or "טרם רץ"
        lines.append(f"\n📌 **{name}** (`{jid}`)\n▫️ {state} | ⏱️ {sched} | 📊 `{status}`")
    return "\n".join(lines)
