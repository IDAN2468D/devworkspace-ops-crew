"""Telegram /phone commands (/phone apps | /phone open <app>) for Android auto-launching."""

from __future__ import annotations

import logging
from typing import Any

from services.notification_service.services.dispatcher import resolve_hook, settings
from services.notification_service.services.pc_actions import resolve_pc_admin_role
from services.notification_service.services.phone_bridge import (
    PhoneBridgeClient,
    PhoneBridgeClientProtocol,
    build_deep_link_markup,
    parse_allowed_android_apps,
)
from services.notification_service.services.telegram_client import _telegram_send_safe
from shared.rbac import Role

logger = logging.getLogger(__name__)

PHONE_COMMANDS = frozenset({"/phone"})
PHONE_HELP_LINE = "- `/phone [apps | open <app>]` — פתיחה אוטומטית של אפליקציות מאושרות ב-Android (MacroDroid + Deep Link)"


async def _send(chat_id: str, text: str, send_fn: Any, reply_markup: dict[str, Any] | None = None) -> None:
    if reply_markup is None:
        await send_fn(chat_id, text)
    else:
        await send_fn(chat_id, text, reply_markup=reply_markup)


async def _handle_phone_open(
    chat_id: str,
    raw_app: str,
    *,
    allowed: dict[str, str],
    requested_by: str,
    bridge_client: PhoneBridgeClientProtocol | None,
    send_fn: Any,
) -> dict[str, Any]:
    app_key = (raw_app or "").strip().lower()
    if app_key not in allowed:
        allowed_list = ", ".join(f"`{k}`" for k in sorted(allowed))
        await _send(chat_id, f"⛔ אפליקציית Android לא מורשית: `{app_key or '(ריק)'}`.\n• מאושרות: {allowed_list}", send_fn)
        return {"ok": False, "status_code": 403, "source": "telegram", "type": "phone_open", "error": "app_not_allowed", "app": app_key}

    deep_link = allowed[app_key]
    webhook_url = (settings.phone_bridge_webhook_url or "").strip()

    if bridge_client is None and not webhook_url:
        markup = build_deep_link_markup(app_key, deep_link)
        await _send(chat_id, f"📲 Webhook ל-Android אינו מוגדר — לחץ לפתיחת `{app_key}` באמצעות Deep Link מאובטח:", send_fn, reply_markup=markup)
        return {
            "ok": True, "source": "telegram", "type": "phone_open", "mode": "deep_link_fallback",
            "app": app_key, "deep_link": deep_link, "reply_markup": markup,
        }

    client: PhoneBridgeClientProtocol
    if bridge_client is not None:
        client = bridge_client
    else:
        try:
            client = PhoneBridgeClient(webhook_url, token=settings.phone_bridge_token)
        except ValueError as exc:
            await _send(chat_id, f"⛔ כתובת `PHONE_BRIDGE_WEBHOOK_URL` אינה תקינה: `{exc}`", send_fn)
            return {
                "ok": False, "status_code": 400, "source": "telegram", "type": "phone_open",
                "error": "invalid_webhook_url", "detail": str(exc), "app": app_key,
            }

    res = await client.launch_app(app_key)
    if not res.get("ok"):
        err = str(res.get("error") or "webhook_failed")
        logger.warning("Android launch failed for '%s' (by=%s): %s", app_key, requested_by, err)
        markup = build_deep_link_markup(app_key, deep_link)
        await _send(chat_id, f"⚠️ הפעלת `{app_key}` דרך MacroDroid נכשלה (`{err}`). אפשר לפתוח ידנית בכפתור:", send_fn, reply_markup=markup)
        return {
            "ok": False, "status_code": 502, "source": "telegram", "type": "phone_open",
            "error": err, "app": app_key, "deep_link": deep_link, "result": res,
        }

    mode = str(res.get("mode") or "webhook")
    await _send(chat_id, f"📲 נשלח טריגר פתיחה אוטומטית ל-Android עבור `{app_key}` (מצב: `{mode}`).", send_fn)
    return {"ok": True, "source": "telegram", "type": "phone_open", "mode": mode, "app": app_key, "result": res}


async def handle_phone_command(
    chat_id: str,
    raw_args: str = "",
    *,
    user_role: str | Role = Role.VIEWER,
    user_id: int | str | None = None,
    requested_by: str = "telegram_user",
    bridge_client: PhoneBridgeClientProtocol | None = None,
    send_fn: Any | None = None,
) -> dict[str, Any]:
    """Handle `/phone apps|open <app>` with strict admin RBAC and PHONE_ALLOWED_APPS allowlist."""
    sender = send_fn or resolve_hook("_telegram_send_safe", _telegram_send_safe)
    resolved_role = resolve_pc_admin_role(user_role, chat_id=chat_id, user_id=user_id)
    if resolved_role is not Role.ADMIN:
        await _send(chat_id, f"⛔ גישה נדחתה (403): הפקודה `/phone` מותרת לתפקיד `admin` בלבד (נוכחי: `{resolved_role.value}`).", sender)
        return {
            "ok": False, "status_code": 403, "source": "telegram", "type": "phone_forbidden",
            "error": "forbidden_admin_only", "role": resolved_role.value,
        }

    subcmd, _, tail = (raw_args or "").strip().partition(" ")
    sub = subcmd.strip().lower()
    allowed = parse_allowed_android_apps(settings.phone_allowed_apps)

    if sub == "apps":
        apps = sorted(allowed.keys())
        webhook_set = bool((settings.phone_bridge_webhook_url or "").strip())
        mode_txt = "MacroDroid HTTPS Webhook" if webhook_set else "Deep-Link Fallback"
        msg = (
            f"📱 **אפליקציות Android מאושרות ({len(apps)})**: " + ", ".join(f"`{a}`" for a in apps)
            + f"\n• מצב נוכחי: `{mode_txt}`\n• להפעלה: `/phone open waze`"
        )
        await _send(chat_id, msg, sender)
        return {"ok": True, "source": "telegram", "type": "phone_apps", "apps": apps, "webhook_configured": webhook_set}

    if sub in ("open", "app"):
        return await _handle_phone_open(
            chat_id, tail, allowed=allowed, requested_by=requested_by, bridge_client=bridge_client, send_fn=sender
        )

    await _send(
        chat_id,
        "📱 שימוש בפקודת `/phone` (`admin` בלבד):\n"
        "• `/phone apps` — רשימת אפליקציות Android מאושרות\n"
        "• `/phone open <app>` — פתיחה אוטומטית דרך MacroDroid או Deep Link",
        sender,
    )
    return {"ok": False, "status_code": 400, "source": "telegram", "type": "phone_help", "error": "unknown_subcommand"}
