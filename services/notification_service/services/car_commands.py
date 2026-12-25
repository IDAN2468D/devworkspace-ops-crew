"""Phase 35D: Telegram `/car` command handlers (status, log, insurance, cost)."""

from __future__ import annotations

import logging
from typing import Any

from services.notification_service.services.dispatcher import resolve_hook
from services.notification_service.services.telegram_client import _telegram_send_safe
from shared.schemas_phase35_subs import mask_pan
from shared.schemas_phase35_vehicle import (
    InsuranceComparisonResult,
    VehicleEnergyLog,
    mask_israeli_id,
    mask_license_plate,
)

logger = logging.getLogger(__name__)
CAR_HELP_LINE = "- `/car [status | log <ק״מ> <עלות_₪> [קוט״ש/ליטר] | insurance <קודם_₪> <חידוש_₪> [מבטחת] | cost]` — ניהול רכב/EV ותחזוקה"
_WRITE_ROLES: frozenset[str] = frozenset({"developer", "admin"})


def _mask(text: str) -> str:
    return mask_pan(mask_israeli_id(mask_license_plate(text or "")))


def _call_backend(action: str, tenant_id: str, **kwargs: Any) -> dict[str, Any] | None:
    try:
        from services.mcp_server_service.tools_vehicle_ops import vehicle_ev_ops

        return vehicle_ev_ops(action=action, tenant_id=tenant_id, **kwargs)
    except Exception:
        return None


def _offline_insurance(prev_ils: float, renew_ils: float, insurer: str, tenant_id: str) -> dict[str, Any]:
    delta = round(renew_ils - prev_ils, 2)
    hike_pct = round((delta / prev_ils) * 100.0, 2) if prev_ils > 0 else 0.0
    alert = hike_pct > 10.0
    return InsuranceComparisonResult(
        tenant_id=tenant_id, insurer=insurer, previous_ils=prev_ils, renewal_ils=renew_ils,
        delta_ils=delta, hike_pct=hike_pct, hike_alert=alert,
        untrusted_source="insurance_quote", read_only=True,
        summary_he=f"התייקרות של {hike_pct:.1f}% ({'התראה!' if alert else 'בטווח תקין'})",
    ).model_dump(mode="json")


async def handle_car_command(
    chat_id: str, raw_args: str = "", *, tenant_id: str = "default",
    user_role: str = "viewer", send_fn: Any | None = None,
) -> dict[str, Any]:
    """Dispatch `/car status|log|insurance|cost` with plate/ID masking and RTL cards."""
    sender = send_fn or resolve_hook("_telegram_send_safe", _telegram_send_safe)
    role = (user_role or "viewer").strip().lower()
    text = (raw_args or "").strip()
    if not text:
        await sender(chat_id, f"ℹ️ שימוש:\n{CAR_HELP_LINE}")
        return {"ok": True, "source": "telegram", "type": "car_help", "read_only": True}
    sub_tok, _, rest = text.partition(" ")
    sub, parts = sub_tok.lower(), rest.split()
    try:
        if sub == "status":
            res = _call_backend("status", tenant_id)
            st = (res if isinstance(res, dict) and res.get("ok") else None) or {}
            alerts = st.get("renewal_alerts") or st.get("renewals") or []
            vehicles = st.get("vehicles") or []
            avg_cpk = float(st.get("avg_cost_per_km_ils", 0.0))
            raw_plate = st.get("masked_plate") or (vehicles[0].get("masked_plate") if vehicles and isinstance(vehicles[0], dict) else "")
            plate = _mask(str(raw_plate or "לא מוגדר"))
            lines = [f"🚗 **סטטוס רכב / EV (`{tenant_id}`)** | לוחית: `{plate}`", f"• **עלות ממוצעת לק״מ:** `₪{avg_cpk:.2f}`"]
            if alerts:
                lines.extend(f"• **{a.get('kind')}** — יעד `{a.get('due_date')}` (`{a.get('days_remaining')} ימים`, `{a.get('alert_level')}`)" for a in alerts[:5])
            else:
                lines.append("✅ אין התראות חידוש טסט/ביטוח דחופות ב-30 הימים הקרובים.")
            await sender(chat_id, _mask("\n".join(lines)))
            return {"ok": True, "source": "telegram", "type": "car_status", "read_only": True, "status": st}
        if sub == "log":
            if role not in _WRITE_ROLES:
                await sender(chat_id, "⛔ תיעוד נסיעה/טעינה מחייב הרשאת developer או admin.")
                return {"ok": False, "source": "telegram", "type": "car_forbidden", "status_code": 403}
            if len(parts) < 2:
                await sender(chat_id, "⚠️ שימוש: `/car log 400 64 [kwh_or_liters]`")
                return {"ok": False, "source": "telegram", "type": "car_invalid", "status_code": 400}
            dist_km, cost_ils = float(parts[0]), float(parts[1])
            units = float(parts[2]) if len(parts) >= 3 else 0.0
            cpk = round(cost_ils / dist_km, 4) if dist_km > 0 else 0.0
            res = _call_backend("log_cost", tenant_id, distance_km=dist_km, energy_cost_ils=cost_ils, kwh_or_liters=units)
            entry = (res if isinstance(res, dict) and res.get("ok") else None) or VehicleEnergyLog(
                tenant_id=tenant_id, distance_km=dist_km, energy_cost_ils=cost_ils,
                kwh_or_liters=units, cost_per_km_ils=cpk,
            ).model_dump(mode="json")
            await sender(chat_id, f"⚡ **נרשם תדלוק / טעינת EV:**\n• **מרחק:** `{dist_km:.1f} ק״מ` | **עלות:** `₪{cost_ils:.2f}`\n• **עלות לק״מ:** `₪{float(entry.get('cost_per_km_ils', cpk)):.2f}`")
            return {"ok": True, "source": "telegram", "type": "car_log", "entry": entry}
        if sub == "insurance":
            if len(parts) < 2:
                await sender(chat_id, "⚠️ שימוש: `/car insurance 5000 5850 [שם מבטחת]`")
                return {"ok": False, "source": "telegram", "type": "car_invalid", "status_code": 400}
            prev_ils, renew_ils = float(parts[0]), float(parts[1])
            insurer = _mask(" ".join(parts[2:])) if len(parts) >= 3 else "ללא שם"
            res = _call_backend("compare_insurance", tenant_id, previous_ils=prev_ils, renewal_ils=renew_ils, insurer=insurer)
            cmp = (res if isinstance(res, dict) and res.get("ok") else None) or _offline_insurance(prev_ils, renew_ils, insurer, tenant_id)
            badge = "🚨 **התראת התייקרות >10%**" if cmp.get("hike_alert") else "✅ בטווח תקין"
            msg = (
                f"🛡️ **השוואת חידוש ביטוח ({insurer})**\n"
                f"• **קודם:** `₪{prev_ils:.2f}` | **חידוש:** `₪{renew_ils:.2f}`\n"
                f"• **הפרש:** `₪{float(cmp.get('delta_ils', renew_ils - prev_ils)):.2f}` (`{float(cmp.get('hike_pct', 0.0)):+.1f}%`) — {badge}"
            )
            await sender(chat_id, _mask(msg))
            return {"ok": True, "source": "telegram", "type": "car_insurance", "read_only": True, "comparison": cmp}
        if sub == "cost":
            res = _call_backend("status", tenant_id)
            st = (res if isinstance(res, dict) and res.get("ok") else None) or {}
            avg_cpk = float(st.get("avg_cost_per_km_ils", 0.0))
            total_ils = float(st.get("total_energy_cost_ils", 0.0))
            await sender(chat_id, f"💰 **סיכום עלויות רכב (`{tenant_id}`):**\n• **עלות מצטברת:** `₪{total_ils:.2f}`\n• **ממוצע לק״מ:** `₪{avg_cpk:.2f}`")
            return {"ok": True, "source": "telegram", "type": "car_cost", "read_only": True, "status": st}
        await sender(chat_id, f"⚠️ תת-פקודה לא מוכרת `{sub}`.\n{CAR_HELP_LINE}")
        return {"ok": False, "source": "telegram", "type": "car_invalid", "status_code": 400}
    except Exception as exc:
        logger.warning("Telegram /car command failed (%s): %s", sub, exc)
        await sender(chat_id, f"⚠️ שירות ניהול הרכב אינו זמין כרגע (`{type(exc).__name__}`). נסה שוב בעוד רגע.")
        return {"ok": False, "source": "telegram", "type": "car_error", "status_code": 503}


__all__ = ["CAR_HELP_LINE", "handle_car_command"]
