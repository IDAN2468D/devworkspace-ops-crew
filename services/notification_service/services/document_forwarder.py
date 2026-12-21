"""Phase 20: Telegram document/receipt/photo forwarding to document_ingestion_service (:8011)."""

from __future__ import annotations

import base64
import logging
import os
from typing import Any

import httpx

from services.notification_service.multimodal import TelegramSender, fetch_telegram_file
from shared.schemas_phase20 import DocumentUploadRequest

logger = logging.getLogger(__name__)

ALLOWED_DOC_EXTENSIONS: frozenset[str] = frozenset({"pdf", "png", "jpg", "webp"})
MAX_DOC_FILE_BYTES = 15 * 1024 * 1024
_EXT_MIME: dict[str, str] = {
    "pdf": "application/pdf",
    "png": "image/png",
    "jpg": "image/jpeg",
    "webp": "image/webp",
}
_DOC_CAPTION_KEYWORDS: tuple[str, ...] = (
    "קבלה", "חשבונית", "חוזה", "מסמך", "סרוק", "ocr",
    "receipt", "invoice", "contract", "scan", "document", "doc:",
)


def has_document_message(message: dict[str, Any]) -> bool:
    doc = message.get("document")
    return isinstance(doc, dict) and bool(doc.get("file_id"))


def is_document_photo_message(message: dict[str, Any]) -> bool:
    photos = message.get("photo")
    if not (isinstance(photos, list) and photos and isinstance(photos[-1], dict) and photos[-1].get("file_id")):
        return False
    caption = str(message.get("caption") or "").strip().lower()
    return any(kw in caption for kw in _DOC_CAPTION_KEYWORDS)


def _infer_doc_type_hint(filename: str, caption: str) -> str | None:
    text = f"{filename} {caption}".lower()
    if "קבלה" in text or "receipt" in text:
        return "receipt"
    if "חשבונית" in text or "invoice" in text:
        return "invoice"
    if "חוזה" in text or "contract" in text:
        return "contract"
    return None


def _extract_file_meta(message: dict[str, Any]) -> tuple[str, str, str, int]:
    if has_document_message(message):
        doc = message["document"]
        file_id = str(doc.get("file_id") or "")
        filename = str(doc.get("file_name") or f"telegram_{file_id}.pdf").strip()
        mime = str(doc.get("mime_type") or "").strip().lower()
        size = int(doc.get("file_size") or 0)
        return file_id, filename, mime, size
    photo = (message.get("photo") or [{}])[-1]
    file_id = str(photo.get("file_id") or "")
    size = int(photo.get("file_size") or 0)
    return file_id, f"telegram_photo_{file_id[:12]}.jpg", "image/jpeg", size


def _validate_extension(filename: str) -> str | None:
    clean = (filename or "").strip()
    if "/" in clean or "\\" in clean or ".." in clean or "." not in clean:
        return None
    ext = clean.rsplit(".", 1)[-1].lower()
    return ext if ext in ALLOWED_DOC_EXTENSIONS else None


async def handle_document_message(
    message: dict[str, Any],
    *,
    settings: Any,
    send_reply: TelegramSender | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Forward an allowed Telegram document/receipt photo (<=15MB) to document_ingestion_service."""
    chat_id = str((message.get("chat") or {}).get("id") or "")
    caption = str(message.get("caption") or "").strip()
    tenant_id = str(message.get("tenant_id") or "default").strip() or "default"
    file_id, filename, mime, declared_size = _extract_file_meta(message)
    ext = _validate_extension(filename)
    if ext is None:
        if send_reply and chat_id:
            await send_reply(chat_id, "⛔ פורמט קובץ לא נתמך. מותר להעלות רק: PDF, PNG, JPG, WEBP.", None)
        return {"ok": False, "source": "telegram", "type": "document_ingestion", "error": "unsupported_extension", "filename": filename}
    if declared_size > MAX_DOC_FILE_BYTES:
        if send_reply and chat_id:
            await send_reply(chat_id, "⛔ הקובץ גדול מדי (מקסימום 15MB).", None)
        return {"ok": False, "source": "telegram", "type": "document_ingestion", "error": "file_too_large", "size_bytes": declared_size}

    bot_token = str(getattr(settings, "telegram_bot_token", "") or "")
    use_dry = dry_run or not bot_token
    raw_bytes, _ = await fetch_telegram_file(file_id, bot_token, dry_run=use_dry)
    if len(raw_bytes) > MAX_DOC_FILE_BYTES:
        if send_reply and chat_id:
            await send_reply(chat_id, "⛔ הקובץ גדול מדי (מקסימום 15MB).", None)
        return {"ok": False, "source": "telegram", "type": "document_ingestion", "error": "file_too_large", "size_bytes": len(raw_bytes)}

    hint = _infer_doc_type_hint(filename, caption)
    req = DocumentUploadRequest(
        filename=filename,
        content_type=mime or _EXT_MIME[ext],
        content_base64=base64.b64encode(raw_bytes).decode("ascii"),
        tenant_id=tenant_id,
        doc_type_hint=hint,
        source="telegram",
        ocr_langs=os.getenv("DOC_OCR_LANGS", "heb+eng"),
        raw_text_override=caption or None,
    )
    enabled = os.getenv("DOCUMENT_INGESTION_ENABLED", "false").strip().lower() in {"1", "true", "yes"}
    base_url = os.getenv("DOCUMENT_INGESTION_SERVICE_URL", "").strip()
    if dry_run or not (enabled and base_url):
        doc_id = f"doc_tg_{file_id[:8] or 'dry001'}"
        if send_reply and chat_id:
            await send_reply(chat_id, f"📄 מסמך נקלט (dry-run): `{filename}` (`{doc_id}`, סוג: `{hint or 'generic'}`)", None)
        return {"ok": True, "source": "telegram", "type": "document_ingestion", "mode": "dry_run", "chat_id": chat_id, "filename": filename, "doc_id": doc_id, "doc_type": hint or "generic"}

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                f"{base_url.rstrip('/')}/api/v1/documents/ingest",
                json=req.model_dump(mode="json"),
                headers={"X-Tenant-ID": tenant_id},
            )
            resp.raise_for_status()
            data = resp.json()
    except Exception as exc:
        logger.warning("document_ingestion_service forward failed: %s", exc)
        if send_reply and chat_id:
            await send_reply(chat_id, f"⚠️ העברת המסמך `{filename}` לעיבוד נכשלה.", None)
        return {"ok": False, "source": "telegram", "type": "document_ingestion", "error": "upstream_error", "filename": filename}

    doc_id = str(data.get("doc_id") or "")
    doc_type = str(data.get("doc_type") or hint or "generic")
    if send_reply and chat_id:
        await send_reply(chat_id, f"📄 המסמך `{filename}` נקלט ואונדקס (`{doc_id}`, סוג: `{doc_type}`).", None)
    return {"ok": True, "source": "telegram", "type": "document_ingestion", "mode": "live", "chat_id": chat_id, "filename": filename, "doc_id": doc_id, "doc_type": doc_type, "result": data}


async def maybe_forward_document_message(
    message: dict[str, Any], *, settings: Any, send_reply: TelegramSender | None = None, dry_run: bool = False
) -> dict[str, Any] | None:
    """Forward Telegram document or doc-captioned photo if applicable; otherwise return None."""
    if has_document_message(message) or is_document_photo_message(message):
        return await handle_document_message(message, settings=settings, send_reply=send_reply, dry_run=dry_run)
    return None
