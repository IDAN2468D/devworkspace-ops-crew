"""Telegram `/budget [YYYY-MM]` command handler and threshold alert formatter."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from services.document_ingestion_service.budget_sync import (
    DEFAULT_BUDGET_STORE,
    ReceiptBudgetSyncStore,
)
from services.notification_service.services.dispatcher import resolve_hook
from services.notification_service.services.telegram_client import _telegram_send_safe
from shared.schemas_receipt_budget import BudgetThresholdAlert

BUDGET_HELP_LINE = "- `/budget [YYYY-MM]` — סיכום הוצאות וקבלות חודשי (ILS) והתראות סף `80%`/`100%`"
_MONTH_RE = re.compile(r"^\d{4}-\d{2}$")
_ALERT_ICON = {"ok": "🟢", "warning": "🟡", "exceeded": "🔴"}


def format_budget_alert_he(alert: BudgetThresholdAlert) -> str:
    """Format a Hebrew threshold alert for 80% warning or 100% cap breach."""
    icon = _ALERT_ICON.get(alert.alert_status, "🟡")
    label = "חריגה מתקרת התקציב" if alert.alert_status == "exceeded" else "התקרבות לתקרת התקציב (80%+)"
    return (
        f"{icon} **{label} — `{alert.category}` ({alert.month})**\n"
        f"• ניצול: `{alert.spent_ils:.2f} / {alert.monthly_cap_ils:.2f} ILS` (`{alert.utilization_percent:.1f}%`)"
    )


async def handle_budget_command(
    chat_id: str,
    raw_args: str = "",
    *,
    tenant_id: str = "default",
    store: ReceiptBudgetSyncStore | None = None,
    send_fn: Any | None = None,
) -> dict[str, Any]:
    """Send monthly ILS receipt budget summary to Telegram."""
    sender = send_fn or resolve_hook("_telegram_send_safe", _telegram_send_safe)
    month = (raw_args or "").strip() or datetime.now(UTC).strftime("%Y-%m")
    if not _MONTH_RE.match(month):
        await sender(chat_id, "⚠️ פורמט חודש לא תקין. שימוש: `/budget YYYY-MM`")
        return {"ok": False, "status_code": 422, "source": "telegram", "type": "budget_invalid_month", "error": "invalid_month"}
    active_store = store or DEFAULT_BUDGET_STORE
    summary = active_store.summary(month=month, tenant_id=tenant_id)
    lines = [f"💰 **סיכום תקציב קבלות (`{summary.month}`)** — סה\"כ `{summary.total_ils:.2f} ILS` ({summary.receipt_count} קבלות)"]
    for cat, info in summary.categories.items():
        icon = _ALERT_ICON.get(str(info["alert_status"]), "🟢")
        lines.append(f"• {icon} `{cat}`: `{float(info['spent_ils']):.2f} / {float(info['cap_ils']):.2f} ILS` (`{float(info['utilization_percent']):.1f}%`)")
    if summary.alerts:
        lines.append(f"⚠️ התראות סף פעילות: `{len(summary.alerts)}`")
    await sender(chat_id, "\n".join(lines))
    return {"ok": True, "source": "telegram", "type": "budget_summary", "summary": summary.model_dump(mode="json")}
