"""Phase 35A: Telegram `/subs` command handlers (scan, list, burn, cancel)."""

from __future__ import annotations

import logging
import re
from typing import Any

from services.notification_service.services.dispatcher import resolve_hook
from services.notification_service.services.telegram_client import _telegram_send_safe
from shared.schemas_phase35_subs import (
    SubscriptionBurnSummary,
    SubscriptionRecord,
    SubscriptionScanReport,
    mask_pan,
)
from shared.schemas_phase35_vehicle import mask_israeli_id, mask_license_plate

logger = logging.getLogger(__name__)
SUBS_HELP_LINE = "- `/subs [scan <שורה | שורה> | list | burn | cancel <ספק>]` — צייד מנויים וחישוב שריפה שנתית"
_WRITE_ROLES: frozenset[str] = frozenset({"developer", "admin"})
_HITL_ACTION = "subscription_cancel_draft"
_NUM_RE = re.compile(r"(\d+(?:[.,]\d+)?)")
_MASKED_PAN_RE = re.compile(r"\*{4}-\*{4}-\*{4}-\d{4}")


def _mask(text: str) -> str:
    return mask_license_plate(mask_israeli_id(mask_pan(text or "")))


def _offline_scan(raw_text: str, tenant_id: str) -> SubscriptionScanReport:
    """Parse pipe/newline-separated `Vendor Amount` rows and detect hikes >10%."""
    entries = [seg.strip() for seg in re.split(r"[|\n;]+", raw_text) if seg.strip()]
    seen: dict[str, list[float]] = {}
    cards: dict[str, str] = {}
    masked_count = 0
    for row in entries:
        cleaned = _mask(row)
        if cleaned != row:
            masked_count += 1
        card_m = _MASKED_PAN_RE.search(cleaned)
        no_pan = _MASKED_PAN_RE.sub("", cleaned)
        nums = _NUM_RE.findall(no_pan.replace("₪", ""))
        if not nums:
            continue
        vendor = re.sub(r"[₪$€,\d.]+", "", no_pan).strip(" -:") or "מנוי"
        seen.setdefault(vendor, []).append(float(nums[-1].replace(",", ".")))
        if card_m:
            cards[vendor] = card_m.group(0)

    subs, dups = [], []
    for vendor, amounts in seen.items():
        latest, prev = amounts[-1], (amounts[-2] if len(amounts) >= 2 else None)
        pct = round(((latest - prev) / prev) * 100.0, 2) if prev and prev > 0 else 0.0
        hike_alert, is_dup = pct > 10.0, len(amounts) >= 2 and prev == latest
        flags: list[Any] = [f for f, ok in (("price_hike", hike_alert), ("duplicate_plan", is_dup)) if ok] or ["normal"]
        dups.extend([vendor] if is_dup else [])
        subs.append(SubscriptionRecord(
            sub_id=f"sub_{vendor.lower().replace(' ', '_')[:20]}",
            tenant_id=tenant_id, vendor=vendor, amount_ils=latest, previous_amount_ils=prev,
            cadence="monthly", monthly_ils=round(latest, 2), annual_ils=round(latest * 12, 2),
            price_hike_pct=pct, price_hike_alert=hike_alert, duplicate=is_dup,
            card_last4_masked=cards.get(vendor, ""), flags=flags,
        ))
    hikes = [s for s in subs if s.price_hike_alert]
    monthly = round(sum(s.monthly_ils for s in subs), 2)
    annual = round(monthly * 12, 2)
    return SubscriptionScanReport(
        tenant_id=tenant_id, subscriptions=subs, price_hikes=hikes, duplicates=dups,
        monthly_burn_ils=monthly, annual_burn_ils=annual, masked_pan_count=masked_count,
        untrusted_source="subs_statement", read_only=True,
        summary_he=f"זוהו {len(subs)} מנויים, {len(hikes)} התייקרויות >10% ושריפה שנתית של ₪{annual:.2f}.",
    )


def _call_backend(action: str, tenant_id: str, **kwargs: Any) -> dict[str, Any] | None:
    try:
        from services.mcp_server_service.tools_subscriptions import subscription_vampire_audit

        return subscription_vampire_audit(action=action, tenant_id=tenant_id, **kwargs)
    except Exception:
        return None


def _fmt_scan(rep: dict[str, Any]) -> str:
    subs = rep.get("subscriptions") or []
    hikes = rep.get("price_hikes") or []
    lines = [
        f"💳 **דוח סריקת מנויים (`{rep.get('tenant_id', 'default')}`)**",
        f"• **סה״כ חודשי:** `₪{float(rep.get('monthly_burn_ils', 0.0)):.2f}` | **שנתי:** `₪{float(rep.get('annual_burn_ils', 0.0)):.2f}`",
        f"• **מנויים:** `{len(subs)}` | **התייקרויות >10%:** `{len(hikes)}` | **כפילויות:** `{len(rep.get('duplicates') or [])}`",
    ]
    for h in hikes[:5]:
        card = f" ({h.get('card_last4_masked')})" if h.get("card_last4_masked") else ""
        lines.append(f"🚨 **{h.get('vendor')}**{card}: `₪{float(h.get('previous_amount_ils') or 0):.2f}` ← `₪{float(h.get('amount_ils') or 0):.2f}` (`+{float(h.get('price_hike_pct') or 0):.1f}%`)")
    if not hikes and subs:
        lines.append("✅ לא זוהו התייקרויות חריגות מעל 10%.")
    return _mask("\n".join(lines))


async def handle_subs_command(
    chat_id: str, raw_args: str = "", *, tenant_id: str = "default",
    user_role: str = "viewer", send_fn: Any | None = None,
) -> dict[str, Any]:
    """Dispatch `/subs scan|list|burn|cancel` with RTL Hebrew output and full error safety."""
    sender = send_fn or resolve_hook("_telegram_send_safe", _telegram_send_safe)
    role = (user_role or "viewer").strip().lower()
    text = (raw_args or "").strip()
    if not text:
        await sender(chat_id, f"ℹ️ שימוש:\n{SUBS_HELP_LINE}")
        return {"ok": True, "source": "telegram", "type": "subs_help", "read_only": True}
    sub_tok, _, rest = text.partition(" ")
    sub, tail = sub_tok.lower(), rest.strip()
    try:
        if sub == "scan":
            if not tail:
                await sender(chat_id, "⚠️ שימוש: `/subs scan Netflix 54.90 | Netflix 69.90`")
                return {"ok": False, "source": "telegram", "type": "subs_invalid", "status_code": 400}
            res = _call_backend("scan", tenant_id, statement_text=_mask(tail))
            rep = (res if isinstance(res, dict) and res.get("ok") else None) or _offline_scan(tail, tenant_id).model_dump(mode="json")
            await sender(chat_id, _fmt_scan(rep))
            return {"ok": True, "source": "telegram", "type": "subs_scan", "read_only": True, "report": rep}
        if sub == "list":
            res = _call_backend("list", tenant_id)
            rows = (res.get("subscriptions") if isinstance(res, dict) and res.get("ok") else []) or []
            msg = "📭 אין מנויים שמורים במעקב עדיין." if not rows else "📋 **מנויים במעקב:**\n" + "\n".join(f"• **{r.get('vendor')}** — `₪{float(r.get('monthly_ils', 0.0)):.2f}`/חודש" for r in rows[:10])
            await sender(chat_id, _mask(msg))
            return {"ok": True, "source": "telegram", "type": "subs_list", "read_only": True, "subscriptions": rows}
        if sub == "burn":
            res = _call_backend("burn_summary", tenant_id)
            summary = (res if isinstance(res, dict) and res.get("ok") else None) or SubscriptionBurnSummary(tenant_id=tenant_id).model_dump(mode="json")
            msg = f"🔥 **סיכום שריפת מנויים (`{tenant_id}`)**\n• **חודשי:** `₪{float(summary.get('monthly_burn_ils', 0.0)):.2f}`\n• **שנתי:** `₪{float(summary.get('annual_burn_ils', 0.0)):.2f}`\n• **מנויים פעילים:** `{summary.get('count', 0)}` | **התייקרויות:** `{summary.get('hike_count', 0)}`"
            await sender(chat_id, _mask(msg))
            return {"ok": True, "source": "telegram", "type": "subs_burn", "read_only": True, "summary": summary}
        if sub == "cancel":
            if role not in _WRITE_ROLES:
                await sender(chat_id, "⛔ הכנת טיוטת ביטול מנוי מחייבת הרשאת developer או admin.")
                return {"ok": False, "source": "telegram", "type": "subs_forbidden", "status_code": 403}
            if not tail:
                await sender(chat_id, "⚠️ שימוש: `/subs cancel <שם ספק>`")
                return {"ok": False, "source": "telegram", "type": "subs_invalid", "status_code": 400}
            vendor = _mask(tail)
            _call_backend("propose_cancel_draft", tenant_id, vendor=vendor)
            await sender(chat_id, f"🛡️ **טיוטת ביטול מנוי עבור `{vendor}` ממתינה לאישור HITL**\n• מדיניות: `{_HITL_ACTION}` | סיכון: `HIGH` | auto_approve: `false`")
            return {"ok": True, "source": "telegram", "type": "subs_cancel_draft", "vendor": vendor, "approval_action": _HITL_ACTION, "hitl_required": True, "executed": False, "allow_auto_approve": False}
        await sender(chat_id, f"⚠️ תת-פקודה לא מוכרת `{sub}`.\n{SUBS_HELP_LINE}")
        return {"ok": False, "source": "telegram", "type": "subs_invalid", "status_code": 400}
    except Exception as exc:
        logger.warning("Telegram /subs command failed (%s): %s", sub, exc)
        await sender(chat_id, f"⚠️ שירות צייד המנויים אינו זמין כרגע (`{type(exc).__name__}`). נסה שוב בעוד רגע.")
        return {"ok": False, "source": "telegram", "type": "subs_error", "status_code": 503}


__all__ = ["SUBS_HELP_LINE", "handle_subs_command"]
