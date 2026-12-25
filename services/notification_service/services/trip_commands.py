"""Phase 35B: Telegram `/trip` command handlers (search, watch, pack, list) — Read-Only."""

from __future__ import annotations

import logging
from typing import Any

from services.notification_service.services.dispatcher import resolve_hook
from services.notification_service.services.telegram_client import _telegram_send_safe
from shared.schemas_phase35_subs import mask_pan
from shared.schemas_phase35_travel import (
    TLVPackingListResponse,
    TLVSearchResponse,
    TravelSeason,
)
from shared.schemas_phase35_vehicle import mask_israeli_id, mask_license_plate

logger = logging.getLogger(__name__)
TRIP_HELP_LINE = "- `/trip [search <יעד> <טיסה$> <כבודה$> [fx] | watch <יעד> <יעד_₪> | pack <יעד> <ימים> <עונה> | list]` — רדאר טיסות מ-TLV (קריאה בלבד)"
_WRITE_ROLES: frozenset[str] = frozenset({"developer", "admin"})
_SEASONS: frozenset[str] = frozenset({"spring", "summer", "autumn", "winter"})
_PACK_BASE = ["דרכון בתוקף וביטוח נסיעות", "מטען וכבלים + מתאם שקעים", "תרופות בסיסיות ותיק רחצה"]
_PACK_BY_SEASON = {
    "winter": ["מעיל חם ועמיד לגשם", "סוודר/שכבה תרמית", "צעיף, כובע וכפפות", "נעליים אטומות למים"],
    "summer": ["קרם הגנה וכובע שמש", "משקפי שמש ובקבוק מים", "בגדים קלילים ונושמים", "בגד ים"],
    "spring": ["ג׳קט קל לערב", "שכבות נוחות", "מטרייה מתקפלת", "נעלי הליכה נוחות"],
    "autumn": ["מעיל קל/קרדיגן", "מטרייה מתקפלת", "נעליים סגורות", "חולצות ארוכות"],
}


def _mask(text: str) -> str:
    return mask_license_plate(mask_israeli_id(mask_pan(text or "")))


def _call_backend(action: str, tenant_id: str, **kwargs: Any) -> dict[str, Any] | None:
    try:
        from services.mcp_server_service.tools_travel_tlv import tlv_travel_deal_radar

        return tlv_travel_deal_radar(action=action, tenant_id=tenant_id, **kwargs)
    except Exception:
        return None


def _offline_search(dest: str, base_usd: float, bag_usd: float, fx: float, tenant_id: str) -> dict[str, Any]:
    total = round((base_usd + bag_usd) * fx, 2)
    return TLVSearchResponse(
        origin="TLV", destination=dest.upper(), tenant_id=tenant_id,
        base_usd=base_usd, baggage_usd=bag_usd, fx_rate=fx, total_ils=total,
        untrusted_source="tlv_travel", read_only=True, auto_booking=False,
        summary_he=f"עלות דלת-לדלת מ-TLV ל-{dest.upper()}: ₪{total:.2f} (טיסה + כבודה × {fx:.2f}).",
    ).model_dump(mode="json")


def _offline_pack(dest: str, days: int, season: str, tenant_id: str) -> dict[str, Any]:
    s: TravelSeason = season if season in _SEASONS else "summer"  # type: ignore[assignment]
    items_he = [*_PACK_BASE, f"בגדים ל-{days} ימים", *_PACK_BY_SEASON[s]]
    return TLVPackingListResponse(
        destination=dest, days=days, season=s, tenant_id=tenant_id,
        items=items_he, items_he=items_he, read_only=True, auto_booking=False,
    ).model_dump(mode="json")


async def handle_trip_command(
    chat_id: str, raw_args: str = "", *, tenant_id: str = "default",
    user_role: str = "viewer", send_fn: Any | None = None,
) -> dict[str, Any]:
    """Dispatch `/trip search|watch|pack|list` with strictly read-only guarantees."""
    sender = send_fn or resolve_hook("_telegram_send_safe", _telegram_send_safe)
    role = (user_role or "viewer").strip().lower()
    text = (raw_args or "").strip()
    if not text:
        await sender(chat_id, f"ℹ️ שימוש:\n{TRIP_HELP_LINE}")
        return {"ok": True, "source": "telegram", "type": "trip_help", "read_only": True, "auto_booking": False}
    sub_tok, _, rest = text.partition(" ")
    sub, parts = sub_tok.lower(), rest.split()
    try:
        if sub == "search":
            if len(parts) < 2:
                await sender(chat_id, "⚠️ שימוש: `/trip search ATH 180 45 [fx_rate]`")
                return {"ok": False, "source": "telegram", "type": "trip_invalid", "status_code": 400}
            dest = _mask(parts[0].upper())
            base_usd = float(parts[1])
            bag_usd = float(parts[2]) if len(parts) >= 3 else 0.0
            fx = float(parts[3]) if len(parts) >= 4 else 3.70
            res = _call_backend("search", tenant_id, destination=dest, base_usd=base_usd, baggage_usd=bag_usd, fx_rate=fx)
            data = (res if isinstance(res, dict) and res.get("ok") else None) or _offline_search(dest, base_usd, bag_usd, fx, tenant_id)
            total = float(data.get("total_ils", round((base_usd + bag_usd) * fx, 2)))
            msg = (
                f"✈️ **חיפוש טיסה מ-TLV ל-{dest} (קריאה בלבד)**\n"
                f"• **טיסה:** `${base_usd:.2f}` | **כבודה:** `${bag_usd:.2f}` | **שער:** `{fx:.2f}`\n"
                f"• **עלות דלת-לדלת משוערת:** `₪{total:.2f}`\n"
                "🔒 הזמנה אוטומטית מושבתת (`auto_booking=false`)."
            )
            await sender(chat_id, msg)
            return {"ok": True, "source": "telegram", "type": "trip_search", "read_only": True, "auto_booking": False, "result": data}
        if sub == "watch":
            if role not in _WRITE_ROLES:
                await sender(chat_id, "⛔ שמירת התראת מחיר מחייבת הרשאת developer או admin.")
                return {"ok": False, "source": "telegram", "type": "trip_forbidden", "status_code": 403}
            if len(parts) < 2:
                await sender(chat_id, "⚠️ שימוש: `/trip watch FCO 950`")
                return {"ok": False, "source": "telegram", "type": "trip_invalid", "status_code": 400}
            dest, target = _mask(parts[0].upper()), float(parts[1])
            res = _call_backend("watch", tenant_id, destination=dest, target_ils=target)
            await sender(chat_id, f"🔔 נוספה התראת מחיר עבור **TLV → {dest}** במחיר יעד `₪{target:.2f}` (tenant=`{tenant_id}`).")
            return {"ok": True, "source": "telegram", "type": "trip_watch", "read_only": True, "auto_booking": False, "result": res or {"destination": dest, "target_ils": target}}
        if sub == "pack":
            if not parts:
                await sender(chat_id, "⚠️ שימוש: `/trip pack Rome 5 winter`")
                return {"ok": False, "source": "telegram", "type": "trip_invalid", "status_code": 400}
            dest = _mask(parts[0])
            days = max(1, min(90, int(parts[1]))) if len(parts) >= 2 and parts[1].isdigit() else 4
            season = parts[2].lower() if len(parts) >= 3 and parts[2].lower() in _SEASONS else "summer"
            res = _call_backend("packing_list", tenant_id, destination=dest, days=days, season=season)
            data = (res if isinstance(res, dict) and res.get("ok") else None) or _offline_pack(dest, days, season, tenant_id)
            items = data.get("items_he") or data.get("items") or []
            body = "\n".join(f"• {item}" for item in items[:12])
            await sender(chat_id, f"🧳 **רשימת אריזה ל-{dest} ({days} ימים, `{season}`):**\n{body}")
            return {"ok": True, "source": "telegram", "type": "trip_pack", "read_only": True, "auto_booking": False, "packing_list": data}
        if sub == "list":
            res = _call_backend("list_watches", tenant_id)
            rows = (res.get("watches") if isinstance(res, dict) and res.get("ok") else []) or []
            msg = "📭 אין מסלולים במעקב עדיין." if not rows else "🗺️ **מסלולי טיסה במעקב:**\n" + "\n".join(f"• **TLV → {r.get('destination')}** — יעד `₪{float(r.get('target_ils', 0)):.2f}`" for r in rows[:10])
            await sender(chat_id, msg)
            return {"ok": True, "source": "telegram", "type": "trip_list", "read_only": True, "auto_booking": False, "watches": rows}
        await sender(chat_id, f"⚠️ תת-פקודה לא מוכרת `{sub}`.\n{TRIP_HELP_LINE}")
        return {"ok": False, "source": "telegram", "type": "trip_invalid", "status_code": 400}
    except Exception as exc:
        logger.warning("Telegram /trip command failed (%s): %s", sub, exc)
        await sender(chat_id, f"⚠️ שירות רדאר הטיסות אינו זמין כרגע (`{type(exc).__name__}`). נסה שוב בעוד רגע.")
        return {"ok": False, "source": "telegram", "type": "trip_error", "status_code": 503}


__all__ = ["TRIP_HELP_LINE", "handle_trip_command"]
