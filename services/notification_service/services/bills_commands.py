"""Telegram `/bills` command and Hebrew alert formatters (Phase 27, MCP #65)."""

from __future__ import annotations

import os
from typing import Any

import httpx

from services.israel_lifeops_service.bills_radar import DEFAULT_BILLS_STORE, BillsRadarStore
from services.notification_service.services.dispatcher import resolve_hook
from services.notification_service.services.telegram_client import _telegram_send_safe
from shared.auth_utils import create_jwt_token

BILLS_HELP_LINE = (
    "- `/bills [radar|urgent|anomalies]` — רדאר חשבונות ישראליים וחידושים ממשלתיים "
    "(ארנונה, חשמל, מים, ביטוח/טסט, דרכון)"
)
_URGENCY_ICON = {"ok": "🟢", "upcoming_30d": "🟡", "urgent_7d": "🟠", "overdue": "🔴"}


def _radar_service_url() -> tuple[str | None, float]:
    enabled = os.getenv("ISRAEL_LIFEOPS_ENABLED", "false").strip().lower() in {"1", "true", "yes"}
    url = os.getenv("ISRAEL_LIFEOPS_SERVICE_URL", "").strip().rstrip("/")
    timeout = max(0.5, min(float(os.getenv("IL_HTTP_TIMEOUT_SECONDS", "5.0")), 15.0))
    return (url if (enabled and url) else None), timeout


def _auth_headers(tenant_id: str) -> dict[str, str]:
    secret = os.getenv("JWT_SECRET_KEY", "").strip()
    if not secret:
        return {}
    token = create_jwt_token(
        "notification-service", secret,
        algorithm=os.getenv("JWT_ALGORITHM", "HS256"), expire_minutes=5,
        role="developer", tenant_id=tenant_id,
    )
    return {"Authorization": f"Bearer {token}"}


def format_bill_anomaly_alert_he(report: dict[str, Any]) -> str:
    """Format a PII-stripped Hebrew anomaly alert (>25% rolling baseline)."""
    return (
        f"🚨 **חריגת חשבון — `{report.get('category', '?')}` ({report.get('provider', '?')})**\n"
        f"• סכום: `{float(report.get('amount_ils', 0.0)):.2f} ILS` | "
        f"ממוצע תלת-חודשי: `{float(report.get('baseline_avg_ils', 0.0)):.2f} ILS` "
        f"(`+{float(report.get('delta_percent', 0.0)):.1f}%`)"
    )


def format_renewal_alert_he(item: dict[str, Any]) -> str:
    """Format a Hebrew government/municipal renewal urgency alert."""
    urgency = str(item.get("urgency", "ok"))
    icon = _URGENCY_ICON.get(urgency, "🟡")
    days = int(item.get("days_remaining", 0))
    when_txt = f"איחור של {abs(days)} ימים" if days < 0 else f"בעוד {days} ימים"
    return (
        f"{icon} **חידוש `{item.get('category', '?')}` — {item.get('provider', '?')}**\n"
        f"• יעד: `{item.get('due_date', '?')}` ({when_txt}, סטטוס: `{urgency}`)"
    )


async def _fetch_radar(tenant_id: str, store: BillsRadarStore | None) -> dict[str, Any] | None:
    if store is None:
        base_url, timeout = _radar_service_url()
        if base_url:
            try:
                async with httpx.AsyncClient(timeout=timeout) as client:
                    resp = await client.get(
                        f"{base_url}/api/v1/il/bills/radar",
                        params={"tenant_id": tenant_id},
                        headers=_auth_headers(tenant_id),
                    )
                    resp.raise_for_status()
                    return resp.json()
            except Exception:
                return None
    summary, _ = (store or DEFAULT_BILLS_STORE).radar(tenant_id=tenant_id)
    return summary.model_dump(mode="json")


async def handle_bills_command(
    chat_id: str,
    raw_args: str = "",
    *,
    tenant_id: str = "default",
    store: BillsRadarStore | None = None,
    send_fn: Any | None = None,
) -> dict[str, Any]:
    """Handle Telegram `/bills [radar|urgent|anomalies]` summary command."""
    sender = send_fn or resolve_hook("_telegram_send_safe", _telegram_send_safe)
    mode = (raw_args or "radar").strip().lower().split()[0] if (raw_args or "").strip() else "radar"
    if mode not in ("radar", "urgent", "anomalies"):
        await sender(chat_id, f"⚠️ מצב לא מוכר `{mode}`. שימוש:\n{BILLS_HELP_LINE}")
        return {"ok": False, "status_code": 400, "source": "telegram", "type": "bills_invalid_mode"}

    data = await _fetch_radar(tenant_id=tenant_id, store=store)
    if data is None:
        await sender(chat_id, "⚠️ שירות רדאר החשבונות אינו זמין כרגע. נסה שוב בעוד מספר רגעים.")
        return {"ok": False, "status_code": 503, "source": "telegram", "type": "bills_unavailable", "error_code": "UPSTREAM_UNAVAILABLE"}

    anomalies = data.get("anomalies") or []
    renewals = data.get("urgent_alerts") if mode == "urgent" else (data.get("renewals") or [])
    total = float(data.get("total_monthly_bills_ils", 0.0))
    lines = [
        f"🧾 **רדאר חשבונות וחידושים (`{tenant_id}`)** — סה\"כ `{total:.2f} ILS` "
        f"| חריגות: `{len(anomalies)}` | דחופים: `{data.get('urgent_count', 0)}`"
    ]
    if mode in ("radar", "anomalies"):
        for rep in anomalies[:5]:
            lines.append(format_bill_anomaly_alert_he(rep))
    if mode in ("radar", "urgent"):
        for item in renewals[:5]:
            lines.append(format_renewal_alert_he(item))
    if len(lines) == 1:
        empty_msg = {
            "anomalies": "✅ אין חריגות חשבון פתוחות כרגע.",
            "urgent": "✅ אין חידושים דחופים כרגע.",
            "radar": "✅ אין חריגות פתוחות או חידושים דחופים כרגע.",
        }[mode]
        lines.append(empty_msg)
    await sender(chat_id, "\n".join(lines))
    return {"ok": True, "source": "telegram", "type": f"bills_{mode}", "radar": data}
