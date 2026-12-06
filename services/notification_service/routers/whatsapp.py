"""Meta WhatsApp Cloud API webhook router (GET verify, POST HMAC, multimodal & HITL buttons)."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
from typing import Any

import httpx
from fastapi import APIRouter, HTTPException, Query, Request, status
from fastapi.responses import PlainTextResponse

from services.notification_service.multimodal import (
    default_analyze_screenshot,
    default_transcribe_audio,
)
from services.notification_service.services.dispatcher import (
    _forward_decision_to_hitl,
    resolve_hook,
    settings,
)
from services.notification_service.services.whatsapp_client import normalize_phone, whatsapp_client

logger = logging.getLogger(__name__)
router = APIRouter(tags=["WhatsApp"])


def _wrap_untrusted(content: str, source: str = "whatsapp") -> str:
    escaped = re.sub(r"</\s*untrusted_data\s*>", "&lt;/untrusted_data&gt;", content or "", flags=re.I)
    return f'<untrusted_data source="{source}">\n{escaped}\n</untrusted_data>'


def verify_whatsapp_signature(body: bytes, signature_header: str | None, app_secret: str) -> bool:
    """Verify Meta X-Hub-Signature-256 HMAC-SHA256 header in constant time."""
    if not app_secret or not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(app_secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_header)


def is_allowed_whatsapp_number(phone: str, allowed_csv: str | None = None) -> bool:
    """Check whether sender phone is in WHATSAPP_ALLOWED_NUMBERS (empty allowlist allows all)."""
    raw_allowlist = settings.whatsapp_allowed_numbers if allowed_csv is None else allowed_csv
    allowed = {normalize_phone(n) for n in (raw_allowlist or "").split(",") if normalize_phone(n)}
    if not allowed:
        return True
    return normalize_phone(phone) in allowed


def _parse_whatsapp_button_id(button_id: str) -> tuple[bool, str] | None:
    """Parse 'hitl_approve:<id>' / 'hitl_reject:<id>' (or 'approve:<id>' / 'reject:<id>')."""
    if ":" not in button_id:
        return None
    verb, action_id = button_id.split(":", 1)
    verb_norm = verb.strip().lower()
    action_id_norm = action_id.strip()
    if not action_id_norm:
        return None
    if verb_norm in ("hitl_approve", "approve"):
        return True, action_id_norm
    if verb_norm in ("hitl_reject", "reject"):
        return False, action_id_norm
    return None


async def _forward_to_ops_agent(sender: str, prompt: str, *, source: str = "whatsapp") -> str:
    """Dispatch inbound WhatsApp task to ops-agent-service with safe offline fallback."""
    url = f"{settings.ops_agent_service_url.rstrip('/')}/api/v1/ops/run"
    payload = {"prompt": prompt, "session_id": f"whatsapp:{sender}", "source": source}
    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(url, json=payload)
            resp.raise_for_status()
            data = resp.json()
            return str(data.get("supervisor_output") or "הבקשה טופלה בהצלחה.")
    except Exception as exc:
        logger.warning("WhatsApp ops-agent forward failed for %s: %s", sender, exc)
        return f"הבקשה התקבלה אך שירות הסוכנים אינו זמין כרגע ({exc})."


async def _handle_inbound_message(msg: dict[str, Any]) -> dict[str, Any]:
    """Process one Meta Cloud API inbound message (interactive HITL, text, audio, image)."""
    sender = normalize_phone(str(msg.get("from") or ""))
    msg_type = str(msg.get("type") or "unknown").lower()
    whatsapp_client.record_inbound(sender)

    if msg_type == "interactive":
        button_reply = (msg.get("interactive") or {}).get("button_reply") or {}
        button_id = str(button_reply.get("id") or "")
        parsed = _parse_whatsapp_button_id(button_id)
        if parsed is None:
            return {"sender": sender, "type": "interactive", "status": "ignored_unknown_button", "button_id": button_id}
        approve, action_id = parsed
        forward_decision = resolve_hook("_forward_decision_to_hitl", _forward_decision_to_hitl)
        hitl_resp = await forward_decision(action_id=action_id, approve=approve, note=f"Decided via WhatsApp ({sender})")
        ack = f"✅ פעולה {action_id} אושרה ובוצעה." if approve else f"❌ פעולה {action_id} נדחתה."
        await whatsapp_client.send_text(sender, ack)
        return {"sender": sender, "type": "hitl_button", "action_id": action_id, "approved": approve, "hitl_response": hitl_resp}

    forward_ops = resolve_hook("_forward_to_ops_agent", _forward_to_ops_agent)
    if msg_type == "text":
        body_text = str((msg.get("text") or {}).get("body") or "").strip()
        prompt = f"Inbound WhatsApp message:\n{_wrap_untrusted(body_text, 'whatsapp')}"
        reply = await forward_ops(sender, prompt, source="whatsapp")
        await whatsapp_client.send_text(sender, reply)
        return {"sender": sender, "type": "text", "reply": reply}

    if msg_type in ("audio", "voice"):
        media = msg.get(msg_type) or {}
        media_id = str(media.get("id") or "wa_audio")
        transcript = await default_transcribe_audio(b"", media_id, media)
        prompt = f"Inbound WhatsApp voice message:\n{_wrap_untrusted(transcript, 'whatsapp_audio')}"
        reply = await forward_ops(sender, prompt, source="whatsapp_audio")
        await whatsapp_client.send_text(sender, reply)
        return {"sender": sender, "type": "audio", "media_id": media_id, "transcription": transcript, "reply": reply}

    if msg_type == "image":
        image = msg.get("image") or {}
        media_id = str(image.get("id") or "wa_image")
        caption = str(image.get("caption") or "").strip()
        diag = await default_analyze_screenshot(b"", caption, {"file_id": media_id})
        prompt = f"Inbound WhatsApp image:\n{_wrap_untrusted(json.dumps(diag, ensure_ascii=False), 'whatsapp_image')}"
        reply = await forward_ops(sender, prompt, source="whatsapp_image")
        await whatsapp_client.send_text(sender, reply)
        return {"sender": sender, "type": "image", "media_id": media_id, "diagnostics": diag, "reply": reply}

    return {"sender": sender, "type": msg_type, "status": "unsupported_type"}


@router.get("/api/v1/notifications/whatsapp/webhook")
async def whatsapp_webhook_verify(
    hub_mode: str | None = Query(default=None, alias="hub.mode"),
    hub_verify_token: str | None = Query(default=None, alias="hub.verify_token"),
    hub_challenge: str | None = Query(default=None, alias="hub.challenge"),
) -> PlainTextResponse:
    """Handle Meta WhatsApp Cloud API GET webhook challenge verification."""
    expected = (settings.whatsapp_verify_token or "").strip()
    if hub_mode == "subscribe" and expected and hub_verify_token is not None and hmac.compare_digest(hub_verify_token, expected) and hub_challenge is not None:
        return PlainTextResponse(content=hub_challenge, status_code=status.HTTP_200_OK)
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid WhatsApp webhook verification token")


@router.post("/api/v1/notifications/whatsapp/webhook")
async def whatsapp_webhook_receive(request: Request) -> dict[str, Any]:
    """Receive Meta WhatsApp Cloud API POST webhook events with HMAC-SHA256 verification."""
    body = await request.body()
    app_secret = (settings.whatsapp_app_secret or "").strip()
    if app_secret and not verify_whatsapp_signature(body, request.headers.get("x-hub-signature-256"), app_secret):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing WhatsApp webhook signature (X-Hub-Signature-256)",
        )
    try:
        payload: dict[str, Any] = json.loads(body.decode("utf-8")) if body else {}
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid JSON payload: {exc}") from exc

    processed: list[dict[str, Any]] = []
    ignored: list[dict[str, Any]] = []
    for entry in payload.get("entry") or []:
        for change in (entry or {}).get("changes") or []:
            value = (change or {}).get("value") or {}
            for msg in value.get("messages") or []:
                if not isinstance(msg, dict):
                    continue
                sender = str(msg.get("from") or "")
                if not is_allowed_whatsapp_number(sender):
                    ignored.append({"sender": normalize_phone(sender), "reason": "not_in_allowlist"})
                    continue
                processed.append(await _handle_inbound_message(msg))
    return {"ok": True, "source": "whatsapp", "processed": processed, "ignored": ignored}
