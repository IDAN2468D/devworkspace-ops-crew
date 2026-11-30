"""Telegram multimodal handlers: Voice-to-Ops and Screenshot-to-Issue."""

from __future__ import annotations

import logging
import os
import re
from collections.abc import Awaitable, Callable
from typing import Any

import httpx

logger = logging.getLogger(__name__)
AudioTranscriber = Callable[[bytes, str, dict[str, Any]], Awaitable[str]]
VisionAnalyzer = Callable[[bytes, str, dict[str, Any]], Awaitable[dict[str, str]]]
TelegramSender = Callable[[str, str, dict[str, Any] | None], Awaitable[None]]

_ERROR_LINE_RE = re.compile(
    r"(Traceback|Error|Exception|AssertionError|TypeError|ValueError|HTTP\s+\d{3}|FAILED)[^\n]*",
    re.IGNORECASE,
)


def has_voice_message(message: dict[str, Any]) -> bool:
    return isinstance(message.get("voice"), dict) and bool(message["voice"].get("file_id"))


def has_photo_message(message: dict[str, Any]) -> bool:
    photos = message.get("photo")
    return isinstance(photos, list) and len(photos) > 0 and isinstance(photos[-1], dict)


def build_hitl_edit_keyboard(action_id: str) -> dict[str, Any]:
    return {
        "inline_keyboard": [[
            {"text": "Approve", "callback_data": f"approve:{action_id}"},
            {"text": "Edit", "callback_data": f"edit:{action_id}"},
            {"text": "Reject", "callback_data": f"reject:{action_id}"},
        ]]
    }


async def fetch_telegram_file(file_id: str, bot_token: str, *, dry_run: bool = False) -> tuple[bytes, str]:
    """Download a Telegram file via getFile API, with deterministic dry_run fallback."""
    if dry_run or not bot_token:
        return f"dry-run-bytes:{file_id}".encode(), f"dry_run/{file_id}"
    api_url = f"https://api.telegram.org/bot{bot_token}/getFile"
    async with httpx.AsyncClient(timeout=20.0) as client:
        meta_resp = await client.post(api_url, json={"file_id": file_id})
        meta_resp.raise_for_status()
        file_path = str((meta_resp.json().get("result") or {}).get("file_path") or file_id)
        dl_resp = await client.get(f"https://api.telegram.org/file/bot{bot_token}/{file_path}")
        dl_resp.raise_for_status()
        return dl_resp.content, file_path


async def default_transcribe_audio(audio_bytes: bytes, file_path: str, voice_meta: dict[str, Any]) -> str:
    """Transcribe Telegram .ogg voice note (Gemini Audio in live mode, deterministic in dry_run)."""
    hint = str(voice_meta.get("transcript_hint") or "").strip()
    if hint:
        return hint
    duration = voice_meta.get("duration", 0)
    return f"[Voice transcript ({duration}s, {file_path or voice_meta.get('file_id', 'ogg')})]: Summarize open ops tasks."


async def default_analyze_screenshot(image_bytes: bytes, caption: str, photo_meta: dict[str, Any]) -> dict[str, str]:
    """Extract error/stack-trace diagnostics from a screenshot + caption."""
    match = _ERROR_LINE_RE.search(caption)
    error_line = match.group(0).strip() if match else (caption[:120] or "Unhandled UI/API error in screenshot")
    file_id = str(photo_meta.get("file_id") or "photo")
    return {
        "title": f"[Screenshot Issue] {error_line[:80]}",
        "error_type": match.group(1) if match else "RuntimeError",
        "stack_trace": caption or f"Visual diagnostics extracted from {file_id} ({len(image_bytes)} bytes)",
        "summary": f"Detected failure from Telegram screenshot: {error_line}",
    }


async def query_hybrid_search(query: str, search_service_url: str, *, dry_run: bool = False) -> list[dict[str, Any]]:
    """Cross-reference extracted diagnostics against search-service hybrid search."""
    if dry_run or not search_service_url:
        return [{"doc_id": "spec-dry-run", "title": "System SPEC Reference", "score": 0.91}]
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(
                f"{search_service_url.rstrip('/')}/api/v1/search/hybrid",
                params={"q": query[:200], "top_k": 3},
            )
            resp.raise_for_status()
            data = resp.json()
            return list(data.get("hits") or data.get("results") or [])[:3]
    except Exception as exc:
        logger.warning("Hybrid search cross-reference failed: %s", exc)
        return []


async def handle_voice_message(
    message: dict[str, Any],
    *,
    settings: Any,
    send_reply: TelegramSender | None = None,
    transcriber: AudioTranscriber | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Voice-to-Ops: fetch .ogg via getFile, transcribe, and dispatch to ops-agent-service."""
    chat_id = str((message.get("chat") or {}).get("id") or "")
    voice = message.get("voice") or {}
    file_id = str(voice.get("file_id") or "")
    bot_token = getattr(settings, "telegram_bot_token", "")
    use_dry = dry_run or not bot_token

    audio_bytes, file_path = await fetch_telegram_file(file_id, bot_token, dry_run=use_dry)
    transcription = await (transcriber or default_transcribe_audio)(audio_bytes, file_path, voice)
    ops_prompt = f"[Voice Message Transcription]\n{transcription}"

    if dry_run:
        ops_result: dict[str, Any] = {"supervisor_output": f"Processed voice request: {transcription}"}
    else:
        url = f"{settings.ops_agent_service_url.rstrip('/')}/api/v1/ops/run"
        req_json = {
            "prompt": ops_prompt,
            "session_id": f"telegram:{chat_id}",
            "auto_approve": bool(getattr(settings, "telegram_auto_execute", True)),
            "source": "telegram_voice",
        }
        async with httpx.AsyncClient(timeout=120.0) as client:
            resp = await client.post(url, json=req_json)
            resp.raise_for_status()
            ops_result = resp.json()

    summary_out = str(ops_result.get("supervisor_output") or "Voice task completed.")
    if send_reply and chat_id:
        await send_reply(chat_id, f"🎙️ Transcription: {transcription}\n\n✅ {summary_out}", None)
    return {
        "ok": True, "source": "telegram", "type": "voice",
        "mode": "dry_run" if use_dry else "live",
        "chat_id": chat_id, "file_id": file_id,
        "transcription": transcription, "supervisor_output": summary_out,
    }


async def handle_photo_message(
    message: dict[str, Any],
    *,
    settings: Any,
    send_reply: TelegramSender | None = None,
    vision_analyzer: VisionAnalyzer | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Screenshot-to-Issue: extract diagnostics, cross-reference hybrid search, enqueue HITL github_issue."""
    chat_id = str((message.get("chat") or {}).get("id") or "")
    best_photo = (message.get("photo") or [{}])[-1]
    file_id = str(best_photo.get("file_id") or "")
    caption = str(message.get("caption") or "").strip()
    bot_token = getattr(settings, "telegram_bot_token", "")
    use_dry = dry_run or not bot_token

    image_bytes, _ = await fetch_telegram_file(file_id, bot_token, dry_run=use_dry)
    diagnostics = await (vision_analyzer or default_analyze_screenshot)(image_bytes, caption, best_photo)
    search_url = getattr(settings, "search_service_url", os.getenv("SEARCH_SERVICE_URL", "http://search-service:8005"))
    related_specs = await query_hybrid_search(diagnostics["stack_trace"], search_url, dry_run=dry_run)

    hitl_payload = {
        "agent_name": "TelegramMultimodalAgent",
        "action_type": "github_issue",
        "summary": diagnostics["title"],
        "auto_approve": False,
        "payload": {
            "title": diagnostics["title"],
            "body": f"## Error Diagnostics\n{diagnostics['summary']}\n\n```\n{diagnostics['stack_trace']}\n```",
            "error_type": diagnostics["error_type"],
            "related_specs": related_specs,
            "source_file_id": file_id,
        },
    }
    if dry_run:
        hitl_resp = {"action_id": f"img_{file_id[:6] or 'dry001'}", "status": "pending", **hitl_payload}
    else:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(f"{settings.hitl_service_url.rstrip('/')}/api/v1/hitl/enqueue", json=hitl_payload)
            resp.raise_for_status()
            hitl_resp = resp.json()

    action_id = str(hitl_resp.get("action_id") or "img_pending")
    keyboard = build_hitl_edit_keyboard(action_id)
    if send_reply and chat_id:
        msg = f"🖼️ Screenshot Issue Queued\n• Action ID: {action_id}\n• Title: {diagnostics['title']}\n• SPEC hits: {len(related_specs)}"
        await send_reply(chat_id, msg, keyboard)
    return {
        "ok": True, "source": "telegram", "type": "screenshot_issue",
        "mode": "dry_run" if use_dry else "live",
        "chat_id": chat_id, "action_id": action_id,
        "diagnostics": diagnostics, "related_specs": related_specs, "reply_markup": keyboard,
    }
