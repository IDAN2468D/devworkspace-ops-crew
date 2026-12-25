"""Rich HTML Telegram formatters for HITL execution cards and Local PC Bridge outputs."""

from __future__ import annotations

import html
import json
from typing import Any

_GB = 1024**3
_MB = 1024**2
_DIVIDER = "────────────────────"


def _progress_bar(pct: float, width: int = 10) -> str:
    filled = max(0, min(width, round((pct / 100.0) * width)))
    return f"[{'█' * filled}{'░' * (width - filled)}] {pct:.1f}%"


def _format_disk_usage(items: list[dict[str, Any]]) -> str:
    lines = ["💾 <b>מצב כוננים</b>"]
    for d in items:
        name = html.escape(str(d.get("Name") or "?"))
        free_b, used_b = d.get("Free"), d.get("Used")
        if free_b is None:
            lines.append(f"• <b>כונן {name}:</b> <i>ללא מדיה</i>")
            continue
        free_gb, used_gb = float(free_b) / _GB, float(used_b or 0) / _GB
        total_gb = free_gb + used_gb
        pct = (used_gb / total_gb * 100.0) if total_gb > 0 else 0.0
        lines.append(
            f"• <b>כונן {name}:</b>  <code>{_progress_bar(pct)}</code>\n"
            f"   פנוי: <b>{free_gb:.1f} GB</b> · בשימוש: <b>{used_gb:.1f} GB</b> (סה״כ {total_gb:.1f} GB)"
        )
    return "\n".join(lines)


def _format_top_procs(items: list[dict[str, Any]]) -> str:
    lines = ["⚡ <b>תהליכים מובילים (CPU / RAM)</b>"]
    for idx, p in enumerate(items[:8], start=1):
        name = html.escape(str(p.get("Name") or "unknown"))
        ram_mb = float(p.get("WorkingSet64") or 0) / _MB
        cpu_val = p.get("CPU")
        cpu_str = f"{float(cpu_val):.1f}s" if cpu_val is not None else "—"
        lines.append(f"{idx}. <b>{name}</b> · RAM: <code>{ram_mb:.0f} MB</code> · CPU: <code>{cpu_str}</code>")
    return "\n".join(lines)


def format_pc_stdout_html(stdout: str) -> str:
    """Convert raw PC Bridge JSON or CLI stdout into a clean Hebrew HTML Telegram block."""
    raw = (stdout or "").strip()
    if not raw:
        return ""
    try:
        parsed = json.loads(raw)
    except Exception:
        return f"🖥️ <b>פלט:</b>\n<pre>{html.escape(raw[:700])}</pre>"

    if isinstance(parsed, dict):
        if "Count" in parsed and len(parsed) <= 2:
            return f"🧹 <b>תיקיית TEMP:</b> נמצאו <b>{int(parsed['Count']):,}</b> פריטים <i>(ספירה בטוחה)</i>"
        if "OsName" in parsed:
            os_name = html.escape(str(parsed.get("OsName") or ""))
            os_ver = html.escape(str(parsed.get("OsVersion") or ""))
            return f"🖥️ <b>מידע מערכת</b>\n• <b>מערכת:</b> {os_name}\n• <b>גרסה:</b> <code>{os_ver}</code>"
    elif isinstance(parsed, list) and parsed and isinstance(parsed[0], dict):
        first = parsed[0]
        if {"Name", "Free", "Used"}.issubset(first.keys()):
            return _format_disk_usage(parsed)
        if "Name" in first and ("WorkingSet64" in first or "CPU" in first):
            return _format_top_procs(parsed)

    pretty = json.dumps(parsed, ensure_ascii=False, indent=2)
    return f"🖥️ <b>פלט:</b>\n<pre>{html.escape(pretty[:700])}</pre>"


_ACTION_ICONS = {"vision_click": "🎯", "right_click": "🖱️↩", "drag": "⤢", "open_url": "🌐"}


def _format_autopilot_summary(exec_res: dict[str, Any]) -> str:
    plan_id = html.escape(str(exec_res.get("plan_id") or ""))
    mode = "LIVE 🟢" if exec_res.get("executed") else "DRY-RUN 🟡"
    done = html.escape(str(exec_res.get("steps_completed", exec_res.get("steps_count", 0))))
    total = html.escape(str(exec_res.get("steps_total", done)))
    win = html.escape(str(exec_res.get("window_title") or ""))
    lines = [f"🤖 <b>אוטומציית דסקטופ</b> · {mode}"]
    if win:
        lines.append(f"• <b>חלון יעד:</b> <code>{win}</code>")
    lines.append(f"• <b>שלבים שבוצעו:</b> <b>{done}/{total}</b>")
    if plan_id:
        lines.append(f"• <b>תוכנית:</b> <code>{plan_id}</code>")
    step_results = exec_res.get("step_results")
    if isinstance(step_results, list):
        for idx, step in enumerate(step_results[:6], start=1):
            if not isinstance(step, dict):
                continue
            act_raw = str(step.get("action") or "step")
            row = [f"  {idx}. {_ACTION_ICONS.get(act_raw, '•')} <code>{html.escape(act_raw)}</code>"]
            conf = step.get("vision_confidence")
            if isinstance(conf, (int, float)) and not isinstance(conf, bool):
                pct = round(float(conf) * 100) if 0 <= float(conf) <= 1.0 else round(float(conf))
                row.append(f"🎯 {pct}%")
            if act_raw == "open_url" and (url_raw := str(step.get("url") or step.get("url_preview") or step.get("domain") or "").strip()):
                row.append(f"<code>{html.escape(url_raw[:48])}</code>")
            if step.get("retried") is True:
                row.append("↻")
            lines.append(" ".join(row))
    return "\n".join(lines)


def format_hitl_decision_message(
    action_id: str,
    approve: bool,
    hitl_response: dict[str, Any] | None,
    result_links: list[tuple[str, str]],
    pdf_url: str = "",
) -> tuple[str, str | None]:
    """Build a polished HTML card for rich HITL results, keeping plain ack for empty results."""
    if not approve:
        return f"❌ Action {action_id} rejected", None
    exec_res = (hitl_response or {}).get("execution_result")
    exec_dict = exec_res if isinstance(exec_res, dict) else {}
    exec_stdout = str(exec_dict.get("stdout") or "").strip()
    is_autopilot = bool(exec_dict.get("plan_id") and ("steps_completed" in exec_dict or "steps_count" in exec_dict))

    if not exec_stdout and not is_autopilot and not result_links and not pdf_url:
        return f"✅ Action {action_id} approved and executed", None

    parts = [f"✅ <b>הפעולה אושרה ובוצעה</b> · <code>#{html.escape(action_id)}</code>", _DIVIDER]
    if is_autopilot:
        parts.append(_format_autopilot_summary(exec_dict))
    if exec_stdout:
        parts.append(format_pc_stdout_html(exec_stdout))
    for label, url in result_links:
        parts.append(f"🔗 <a href=\"{html.escape(url, quote=True)}\">{html.escape(label)}</a>")
    if pdf_url:
        parts.append(f"📄 <a href=\"{html.escape(pdf_url, quote=True)}\">צפייה ב-PDF בדרייב</a>")
    return "\n".join(parts), "HTML"
