"""Telegram HITL and session slash-command handlers (/edit, /pending, /clear)."""

from __future__ import annotations

import json
from typing import Any

import httpx
from fastapi import HTTPException

from services.notification_service.channels import build_telegram_payload
from services.notification_service.services.dispatcher import (
    _forward_edit_to_hitl,
    resolve_hook,
    settings,
)
from services.notification_service.services.telegram_client import _telegram_send_safe
from services.notification_service.telegram_ui import format_hitl_card


async def _send_safe(chat_id: str, text: str, reply_markup: dict[str, Any] | None = None) -> None:
    fn = resolve_hook("_telegram_send_safe", _telegram_send_safe)
    await fn(chat_id, text, reply_markup=reply_markup)


async def _handle_edit_command(chat_id: str, action_id: str, raw_edit: str) -> dict[str, Any]:
    """Parse an edit body (plain text or JSON) and PATCH the pending HITL action."""
    cleaned = raw_edit.strip()
    if not action_id.strip() or not cleaned:
        await _send_safe(chat_id, "⚠️ שימוש: /edit <action_id> <טקסט מעודכן או JSON>")
        return {"ok": False, "source": "telegram", "type": "edit", "error": "missing_args"}

    patch_payload: dict[str, Any]
    if cleaned.startswith("{"):
        try:
            parsed = json.loads(cleaned)
            patch_payload = parsed if isinstance(parsed, dict) else {"summary": cleaned}
        except json.JSONDecodeError:
            patch_payload = {"summary": cleaned, "payload": {"body": cleaned}}
    else:
        patch_payload = {"summary": cleaned, "payload": {"body": cleaned}}
    patch_payload.setdefault("edited_via", "telegram")

    try:
        hitl_resp = await _forward_edit_to_hitl(action_id=action_id.strip(), patch_payload=patch_payload)
    except HTTPException as exc:
        await _send_safe(chat_id, f"⚠️ שגיאה בעדכון פעולה '{action_id}': {exc.detail}")
        return {"ok": False, "source": "telegram", "type": "edit", "action_id": action_id, "error": str(exc.detail)}

    kb = build_telegram_payload(chat_id=chat_id, text="", action_id=action_id.strip(), include_edit=True).get(
        "reply_markup"
    )
    await _send_safe(
        chat_id,
        f"✏️ פעולה `{action_id.strip()}` עודכנה בהצלחה!\n• תוכן מעודכן: {cleaned[:300]}",
        reply_markup=kb,
    )
    return {
        "ok": True,
        "source": "telegram",
        "type": "edit",
        "action_id": action_id.strip(),
        "patch": patch_payload,
        "hitl_response": hitl_resp,
    }


async def _handle_pending_command(chat_id: str) -> dict[str, Any]:
    url = f"{settings.hitl_service_url.rstrip('/')}/api/v1/hitl/pending"
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            pending = resp.json()
    except Exception as exc:
        await _send_safe(chat_id, f"⚠️ שגיאה בשליפת תור HITL: {exc}")
        return {"ok": False, "source": "telegram", "type": "pending", "error": str(exc)}

    if not pending:
        await _send_safe(chat_id, "✅ אין כרגע פעולות הממתינות לאישור בתור ה-HITL.")
        return {"ok": True, "source": "telegram", "type": "pending", "count": 0}

    for act in pending[:10]:
        action_id = str(act.get("action_id") or "")
        inner = act.get("payload") if isinstance(act.get("payload"), dict) else {}
        dry_run_preview = act.get("dry_run_preview") or inner.get("dry_run_preview")
        text = format_hitl_card(
            action_id=action_id,
            agent_name=str(act.get("agent_name") or "OpsAgent"),
            action_type=str(act.get("action_type") or "action"),
            summary=str(act.get("summary") or ""),
            dry_run_preview=dry_run_preview,
        )
        kb = build_telegram_payload(chat_id=chat_id, text=text, action_id=action_id, include_edit=True).get(
            "reply_markup"
        )
        await _send_safe(chat_id, text, reply_markup=kb)
    return {"ok": True, "source": "telegram", "type": "pending", "count": len(pending)}


async def _handle_clear_session_command(chat_id: str) -> dict[str, Any]:
    url = f"{settings.ops_agent_service_url.rstrip('/')}/api/v1/ops/sessions/telegram:{chat_id}"
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.delete(url)
            resp.raise_for_status()
    except Exception as exc:
        await _send_safe(chat_id, f"⚠️ שגיאה בניקוי זיכרון השיחה: {exc}")
        return {"ok": False, "source": "telegram", "type": "clear", "error": str(exc)}

    await _send_safe(chat_id, "🧹 זיכרון השיחה של הצ'אט מול הסוכנים אופס בהצלחה.")
    return {"ok": True, "source": "telegram", "type": "clear", "chat_id": chat_id}
