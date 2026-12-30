"""Telegram webhook callback router and callback_query handler."""

from __future__ import annotations

import hmac
import logging
from typing import Any

from fastapi import APIRouter, Header, HTTPException

from services.notification_service.routers.telegram_polling import (  # noqa: F401
    _spawn_bg_task,
    _telegram_poll_loop,
    is_telegram_polling_active,
    start_telegram_polling,
    stop_telegram_polling,
)
from services.notification_service.services.command_router import _process_telegram_message
from services.notification_service.services.dispatcher import (
    _forward_decision_to_hitl,
    _notify_decision_artifacts,
    _parse_decision_token,
    resolve_hook,
    settings,
)
from services.notification_service.services.telegram_client import (
    _extract_hitl_result_links,
    _telegram_api_post,
)
from services.notification_service.services.telegram_formatter import (
    format_hitl_decision_message,
)

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Telegram"])


async def _process_telegram_callback_query(callback_query: dict[str, Any]) -> dict[str, Any]:
    """Process a Telegram inline-button callback_query, decide in HITL, and confirm in chat."""
    callback_query_id = str(callback_query.get("id") or "")
    raw_data = str(callback_query.get("data") or "")
    chat_id = str(
        (callback_query.get("message") or {}).get("chat", {}).get("id")
        or settings.telegram_chat_id
        or ""
    )
    api_post = resolve_hook("_telegram_api_post", _telegram_api_post)

    if raw_data.startswith(("brain_digest:", "brain_contra:", "brain_query:")):
        from services.notification_service.services.brain_commands import handle_brain_command
        prefix, tok = raw_data.split(":", 1)
        tok = tok.strip()
        sub_arg = (f"digest {tok}" if tok.isdigit() else "digest") if prefix == "brain_digest" else ("contradictions" if prefix == "brain_contra" else f"query {'' if tok == 'all' else tok}".strip())
        role = "admin" if settings.telegram_chat_id.strip() and chat_id.strip() == settings.telegram_chat_id.strip() else "viewer"
        if callback_query_id: await api_post("answerCallbackQuery", {"callback_query_id": callback_query_id, "text": f"/brain {sub_arg}"[:180]})  # noqa: E701
        return await handle_brain_command(chat_id, sub_arg, user_role=role)

    if raw_data.startswith(("bills_anomalies:", "bills_renewals:", "bills_appeal:")):
        from services.notification_service.services.il_bills_commands import handle_il_bills_command
        prefix, bid = raw_data.split(":", 1)
        sub_arg = "anomalies" if prefix == "bills_anomalies" else ("renewals" if prefix == "bills_renewals" else f"appeal {'' if bid.strip() == 'all' else bid.strip()}".strip())
        role = "admin" if settings.telegram_chat_id.strip() and chat_id.strip() == settings.telegram_chat_id.strip() else "viewer"
        if callback_query_id:
            await api_post("answerCallbackQuery", {"callback_query_id": callback_query_id, "text": f"/bills {sub_arg}"[:180]})
        return await handle_il_bills_command(chat_id, sub_arg, user_role=role)

    if raw_data.startswith(("mcp_discover:", "mcp_health:")):
        from services.notification_service.services.mcp_broker_commands import handle_mcp_command
        prefix, sid = raw_data.split(":", 1)
        sub_arg = f"{'discover' if prefix == 'mcp_discover' else 'health'} {sid.strip()}".strip()
        role = "admin" if settings.telegram_chat_id.strip() and chat_id.strip() == settings.telegram_chat_id.strip() else "viewer"
        if callback_query_id:
            await api_post("answerCallbackQuery", {"callback_query_id": callback_query_id, "text": f"/mcp {sub_arg}"[:180]})
        return await handle_mcp_command(chat_id, sub_arg, user_role=role)

    if raw_data.startswith(("crm_refresh:", "crm_advance:")):
        from services.notification_service.services.crm_commands import handle_crm_command
        parts = raw_data.split(":", 2)
        sub_arg = "pipeline" if parts[0] == "crm_refresh" else (f"stage {parts[1]} {parts[2]}" if len(parts) == 3 else "pipeline")
        role = "admin" if settings.telegram_chat_id.strip() and chat_id.strip() == settings.telegram_chat_id.strip() else "viewer"
        if callback_query_id:
            await api_post("answerCallbackQuery", {"callback_query_id": callback_query_id, "text": f"/crm {sub_arg}"[:180]})
        return await handle_crm_command(chat_id, sub_arg, user_role=role)

    if raw_data.startswith(("k8s_refresh:", "k8s_restart:")):
        from services.notification_service.services.k8s_commands import handle_k8s_command
        parts = raw_data.split(":", 2)
        sub_arg = f"{parts[1]} {parts[2]}" if parts[0] == "k8s_refresh" and len(parts) == 3 else (f"restart {parts[1]} {parts[2]}" if len(parts) == 3 else "status")
        role = "admin" if settings.telegram_chat_id.strip() and chat_id.strip() == settings.telegram_chat_id.strip() else "viewer"
        if callback_query_id:
            await api_post("answerCallbackQuery", {"callback_query_id": callback_query_id, "text": f"/k8s {sub_arg}"[:180]})
        return await handle_k8s_command(chat_id, sub_arg, user_role=role)

    if raw_data.startswith("edit:"):
        action_id = raw_data.split(":", 1)[1].strip()
        prompt_text = f"✏️ השב להודעה זו או שלח `/edit {action_id} <תוכן חדש>` כדי לעדכן את פעולה {action_id}."
        if callback_query_id:
            await api_post(
                "answerCallbackQuery",
                {"callback_query_id": callback_query_id, "text": f"Reply or /edit {action_id}"},
            )
        if chat_id:
            await api_post("sendMessage", {"chat_id": chat_id, "text": prompt_text})
        return {"ok": True, "source": "telegram", "type": "edit_prompt", "action_id": action_id}

    approve, action_id = _parse_decision_token(raw_data)
    forward_decision = resolve_hook("_forward_decision_to_hitl", _forward_decision_to_hitl)

    try:
        hitl_response = await forward_decision(action_id=action_id, approve=approve, note="Decided via Telegram")
        pdf_result = await _notify_decision_artifacts(
            action_id=action_id, approve=approve, hitl_response=hitl_response, source_label="בטלגרם"
        )
        pdf_url = str((pdf_result or {}).get("url") or "")
        result_links = _extract_hitl_result_links(hitl_response) if approve else []
        toast_text = (
            f"✅ Action {action_id} approved and executed" if approve else f"❌ Action {action_id} rejected"
        )
        ack_text, parse_mode = format_hitl_decision_message(
            action_id=action_id,
            approve=approve,
            hitl_response=hitl_response,
            result_links=result_links,
            pdf_url=pdf_url,
        )
        result: dict[str, Any] = {
            "ok": True,
            "source": "telegram",
            "action_id": action_id,
            "approved": approve,
            "hitl_response": hitl_response,
        }
        if pdf_result:
            result["drive_pdf"] = pdf_result
    except HTTPException as exc:
        result_links = []
        parse_mode = None
        toast_text = f"⚠️ Action {action_id}: {exc.detail}"
        ack_text = toast_text
        result = {
            "ok": False,
            "source": "telegram",
            "action_id": action_id,
            "approved": approve,
            "error": str(exc.detail),
        }

    if callback_query_id:
        await api_post("answerCallbackQuery", {"callback_query_id": callback_query_id, "text": toast_text[:200]})
    if chat_id:
        msg_payload: dict[str, Any] = {"chat_id": chat_id, "text": ack_text}
        if parse_mode:
            msg_payload["parse_mode"] = parse_mode
        if result_links:
            msg_payload["reply_markup"] = {
                "inline_keyboard": [[{"text": lbl, "url": url}] for lbl, url in result_links[:4]]
            }
        await api_post("sendMessage", msg_payload)
    return result


@router.post("/api/v1/notifications/telegram/callback")
async def telegram_callback(
    update: dict[str, Any],
    x_telegram_bot_api_secret_token: str | None = Header(default=None),
) -> dict[str, Any]:
    if settings.telegram_webhook_secret:
        if not x_telegram_bot_api_secret_token or not hmac.compare_digest(
            x_telegram_bot_api_secret_token, settings.telegram_webhook_secret
        ):
            raise HTTPException(status_code=403, detail="Invalid Telegram webhook secret token")

    callback_query = update.get("callback_query")
    if isinstance(callback_query, dict):
        raw_data = str(callback_query.get("data") or "")
        if raw_data.startswith(("edit:", "k8s_refresh:", "k8s_restart:", "crm_refresh:", "crm_advance:", "mcp_discover:", "mcp_health:", "bills_anomalies:", "bills_renewals:", "bills_appeal:", "brain_digest:", "brain_contra:", "brain_query:")):
            return await _process_telegram_callback_query(callback_query)
        approve, action_id = _parse_decision_token(raw_data)
        forward_decision = resolve_hook("_forward_decision_to_hitl", _forward_decision_to_hitl)
        hitl_response = await forward_decision(action_id=action_id, approve=approve, note="Decided via Telegram")
        pdf_result = await _notify_decision_artifacts(
            action_id=action_id, approve=approve, hitl_response=hitl_response, source_label="בטלגרם"
        )
        resp_body: dict[str, Any] = {
            "ok": True,
            "source": "telegram",
            "action_id": action_id,
            "approved": approve,
            "hitl_response": hitl_response,
        }
        if pdf_result:
            resp_body["drive_pdf"] = pdf_result
        return resp_body

    message = update.get("message")
    if isinstance(message, dict):
        return await _process_telegram_message(message)

    raise HTTPException(status_code=400, detail="Missing 'callback_query' or 'message' object in update")
