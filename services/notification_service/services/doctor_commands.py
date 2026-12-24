"""Telegram `/doctor [all|ports|env|bridge]` command handler (Read-Only)."""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any

import httpx

from services.local_pc_bridge.dev_doctor_router import collect_doctor_report
from services.local_pc_bridge.security_guard import compute_bridge_hmac
from services.notification_service.services.dispatcher import resolve_hook, settings
from services.notification_service.services.telegram_client import _telegram_send_safe
from shared.schemas_dev_doctor import DoctorReport, DoctorScope

logger = logging.getLogger(__name__)
DOCTOR_HELP_LINE = "- `/doctor [all | ports | env | bridge]` — אבחון סביבת פיתוח מקומית ללא חשיפת סודות"
_VALID_SCOPES: frozenset[str] = frozenset({"all", "ports", "env", "bridge"})
_ICON = {"pass": "✅", "warn": "⚠️", "fail": "❌"}


def _should_use_pc_bridge(repo_root: Path | None) -> bool:
    return repo_root is None and bool(settings.pc_bridge_enabled and settings.pc_bridge_url)


async def _fetch_doctor_from_bridge(scope: DoctorScope) -> DoctorReport | None:
    """Query `GET /pc/doctor/report` on `local_pc_bridge` via HMAC so host ports & `.env` are probed on Windows."""
    ts = str(int(time.time()))
    headers = {
        "X-PC-Bridge-Timestamp": ts,
        "X-PC-Bridge-Signature": compute_bridge_hmac(settings.pc_bridge_secret, ts, b""),
    }
    url = f"{settings.pc_bridge_url.rstrip('/')}/pc/doctor/report"
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.get(url, params={"scope": scope}, headers=headers)
        if resp.status_code < 400:
            return DoctorReport.model_validate(resp.json())
        logger.warning("PC Bridge /pc/doctor/report returned HTTP %s", resp.status_code)
    except Exception as exc:
        logger.warning("PC Bridge /pc/doctor/report failed: %s", exc)
    return None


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
    report = await _fetch_doctor_from_bridge(scope) if _should_use_pc_bridge(repo_root) else None
    if report is None:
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
