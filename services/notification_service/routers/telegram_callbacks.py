"""Extracted Telegram inline callback_query dispatcher (fixes oref_cmd: and adds oref_prof:)."""

from __future__ import annotations

import logging
import sys
from typing import Any

from fastapi import HTTPException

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
from services.notification_service.services.telegram_formatter import format_hitl_decision_message
from shared.schemas_phase45_oref import mask_chat_id

logger = logging.getLogger(__name__)

CALLBACK_PREFIXES: tuple[str, ...] = (
    "edit:", "k8s_refresh:", "k8s_restart:", "crm_refresh:", "crm_advance:",
    "mcp_discover:", "mcp_health:", "bills_anomalies:", "bills_renewals:",
    "bills_appeal:", "brain_digest:", "brain_contra:", "brain_query:",
    "oref_cmd:", "oref_prof:", "oref_shelter:", "oref_chk:", "slo_burn:", "slo_timeline:", "slo_pm:",
)


def _chat_role(chat_id: str) -> str:
    configured = settings.telegram_chat_id.strip()
    return "admin" if configured and chat_id.strip() == configured else "viewer"


def _resolve_api_post() -> Any:
    tg_mod = sys.modules.get("services.notification_service.routers.telegram")
    tg_hook = getattr(tg_mod, "_telegram_api_post", None) if tg_mod is not None else None
    if tg_hook is not None and tg_hook is not _telegram_api_post:
        return tg_hook
    return resolve_hook("_telegram_api_post", _telegram_api_post)


async def process_telegram_callback_query(callback_query: dict[str, Any]) -> dict[str, Any]:
    """Process a Telegram inline-button callback_query, decide in HITL, or route slash command."""
    callback_query_id = str(callback_query.get("id") or "")
    raw_data = str(callback_query.get("data") or "")
    chat_id = str(
        (callback_query.get("message") or {}).get("chat", {}).get("id")
        or settings.telegram_chat_id
        or ""
    )
    api_post = _resolve_api_post()

    if raw_data.startswith(("slo_burn:", "slo_timeline:", "slo_pm:")):
        from services.notification_service.services.telegram_slo_auth import handle_slo_callback

        return await handle_slo_callback(callback_query, api_post=api_post)

    if raw_data.startswith(("brain_digest:", "brain_contra:", "brain_query:")):
        from services.notification_service.routers.telegram_brain_auth import handle_brain_callback

        return await handle_brain_callback(callback_query, api_post=api_post)

    if raw_data.startswith(("bills_anomalies:", "bills_renewals:", "bills_appeal:")):
        from services.notification_service.routers.telegram_bills_auth import (
            handle_il_bills_callback,
        )

        return await handle_il_bills_callback(callback_query, api_post=api_post)

    if raw_data.startswith(("mcp_discover:", "mcp_health:")):
        from services.notification_service.services.mcp_broker_commands import handle_mcp_command

        prefix, sid = raw_data.split(":", 1)
        sub_arg = f"{'discover' if prefix == 'mcp_discover' else 'health'} {sid.strip()}".strip()
        if callback_query_id:
            await api_post("answerCallbackQuery", {"callback_query_id": callback_query_id, "text": f"/mcp {sub_arg}"[:180]})
        return await handle_mcp_command(chat_id, sub_arg, user_role=_chat_role(chat_id))

    if raw_data.startswith(("crm_refresh:", "crm_advance:")):
        from services.notification_service.services.crm_commands import handle_crm_command

        parts = raw_data.split(":", 2)
        sub_arg = "pipeline" if parts[0] == "crm_refresh" else (f"stage {parts[1]} {parts[2]}" if len(parts) == 3 else "pipeline")
        if callback_query_id:
            await api_post("answerCallbackQuery", {"callback_query_id": callback_query_id, "text": f"/crm {sub_arg}"[:180]})
        return await handle_crm_command(chat_id, sub_arg, user_role=_chat_role(chat_id))

    if raw_data.startswith("oref_shelter:"):
        from services.notification_service.services.oref_v3_commands import handle_oref_v3_command

        city = raw_data.split(":", 1)[1].strip()
        if callback_query_id:
            await api_post("answerCallbackQuery", {"callback_query_id": callback_query_id, "text": "/oref shelter"[:180]})
        return await handle_oref_v3_command(chat_id, "shelter", city, user_role=_chat_role(chat_id))

    if raw_data.startswith("oref_chk:"):
        from services.notification_service.services.oref_v3_commands import handle_checkin_callback

        toks = raw_data.split(":", 2)
        sid, st_val = (toks[1].strip() if len(toks) > 1 else ""), (toks[2].strip() if len(toks) > 2 else "safe")
        uid = str((callback_query.get("from") or {}).get("id") or chat_id)
        if callback_query_id:
            await api_post("answerCallbackQuery", {"callback_query_id": callback_query_id, "text": st_val[:180]})
        return await handle_checkin_callback(chat_id, sid, st_val, user_id=uid)

    if raw_data.startswith("oref_cmd:"):
        from services.notification_service.services.oref_commands import handle_oref_command

        sub_arg = raw_data.split(":", 1)[1].strip() or "status"
        if callback_query_id:
            await api_post("answerCallbackQuery", {"callback_query_id": callback_query_id, "text": f"/oref {sub_arg}"[:180]})
        return await handle_oref_command(chat_id, sub_arg, user_role=_chat_role(chat_id))

    if raw_data.startswith("oref_prof:"):
        from services.notification_service.services.oref_profiles import handle_profile_command

        tokens = raw_data.split(":", 2)
        action = (tokens[1].strip() if len(tokens) > 1 else "list") or "list"
        prof_id = tokens[2].strip() if len(tokens) > 2 else ""
        if action == "show" and prof_id:
            sub_arg = f"show {prof_id}"
        elif action == "quiet" and prof_id:
            sub_arg = f"quiet {prof_id} 23:00-07:00"
        else:
            sub_arg = "list"
        if callback_query_id:
            await api_post("answerCallbackQuery", {"callback_query_id": callback_query_id, "text": f"/oref profile {sub_arg}"[:180]})
        logger.debug("Routing oref_prof callback action=%s chat=%s", action, mask_chat_id(chat_id))
        return await handle_profile_command(chat_id, sub_arg, user_role=_chat_role(chat_id))

    if raw_data.startswith(("k8s_refresh:", "k8s_restart:")):
        from services.notification_service.services.k8s_commands import handle_k8s_command

        parts = raw_data.split(":", 2)
        sub_arg = f"{parts[1]} {parts[2]}" if parts[0] == "k8s_refresh" and len(parts) == 3 else (f"restart {parts[1]} {parts[2]}" if len(parts) == 3 else "status")
        if callback_query_id:
            await api_post("answerCallbackQuery", {"callback_query_id": callback_query_id, "text": f"/k8s {sub_arg}"[:180]})
        return await handle_k8s_command(chat_id, sub_arg, user_role=_chat_role(chat_id))

    if raw_data.startswith("edit:"):
        action_id = raw_data.split(":", 1)[1].strip()
        prompt_text = f"✏️ השב להודעה זו או שלח `/edit {action_id} <תוכן חדש>` כדי לעדכן את פעולה {action_id}."
        if callback_query_id:
            await api_post("answerCallbackQuery", {"callback_query_id": callback_query_id, "text": f"Reply or /edit {action_id}"})
        if chat_id:
            await api_post("sendMessage", {"chat_id": chat_id, "text": prompt_text})
        return {"ok": True, "source": "telegram", "type": "edit_prompt", "action_id": action_id}

    approve, action_id = _parse_decision_token(raw_data)
    forward_decision = resolve_hook("_forward_decision_to_hitl", _forward_decision_to_hitl)
    try:
        hitl_response = await forward_decision(action_id=action_id, approve=approve, note="Decided via Telegram")
        pdf_result = await _notify_decision_artifacts(action_id=action_id, approve=approve, hitl_response=hitl_response, source_label="בטלגרם")
        pdf_url = str((pdf_result or {}).get("url") or "")
        result_links = _extract_hitl_result_links(hitl_response) if approve else []
        toast_text = f"✅ Action {action_id} approved and executed" if approve else f"❌ Action {action_id} rejected"
        ack_text, parse_mode = format_hitl_decision_message(
            action_id=action_id, approve=approve, hitl_response=hitl_response,
            result_links=result_links, pdf_url=pdf_url,
        )
        result: dict[str, Any] = {"ok": True, "source": "telegram", "action_id": action_id, "approved": approve, "hitl_response": hitl_response}
        if pdf_result:
            result["drive_pdf"] = pdf_result
    except HTTPException as exc:
        result_links, parse_mode = [], None
        toast_text = f"⚠️ Action {action_id}: {exc.detail}"
        ack_text = toast_text
        result = {"ok": False, "source": "telegram", "action_id": action_id, "approved": approve, "error": str(exc.detail)}

    if callback_query_id:
        await api_post("answerCallbackQuery", {"callback_query_id": callback_query_id, "text": toast_text[:200]})
    if chat_id:
        msg_payload: dict[str, Any] = {"chat_id": chat_id, "text": ack_text}
        if parse_mode:
            msg_payload["parse_mode"] = parse_mode
        if result_links:
            msg_payload["reply_markup"] = {"inline_keyboard": [[{"text": lbl, "url": url}] for lbl, url in result_links[:4]]}
        await api_post("sendMessage", msg_payload)
    return result


__all__ = ["CALLBACK_PREFIXES", "process_telegram_callback_query"]
