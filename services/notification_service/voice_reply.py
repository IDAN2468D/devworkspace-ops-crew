"""Telegram Voice Replies (TTS -> sendVoice) & Simli Mini App launcher helpers."""

from __future__ import annotations

import json
import logging
import re
from collections.abc import AsyncIterator
from typing import Any

import httpx

logger = logging.getLogger(__name__)

_URL_RE = re.compile(r"https?://\S+")
_MD_SYMBOLS_RE = re.compile(r"[*_`~#>]+")
_WHITESPACE_RE = re.compile(r"\s+")
_SENTENCE_BOUNDARY_RE = re.compile(r"(?<=[.!?。؟])\s+|\n+")
_DRY_RUN_AUDIO_BYTES = b"ID3\x03\x00\x00\x00\x00\x00\x00DRY_RUN_VOICE_AUDIO"


def strip_markdown_for_speech(text: str, max_chars: int = 800) -> str:
    """Convert Markdown/URLs into clean spoken text capped for concise voice notes."""
    cleaned = _URL_RE.sub("", text or "")
    cleaned = _MD_SYMBOLS_RE.sub(" ", cleaned)
    cleaned = cleaned.replace("•", ". ").replace("\n", ". ")
    cleaned = _WHITESPACE_RE.sub(" ", cleaned).strip(" .")
    if len(cleaned) > max_chars:
        cleaned = cleaned[:max_chars].rsplit(" ", 1)[0].rstrip(" .,") + "."
    return cleaned


async def synthesize_speech_bytes(
    text: str,
    *,
    voice: str = "he-IL-HilaNeural",
    dry_run: bool = False,
) -> bytes:
    """Synthesize spoken MP3 audio bytes via edge-tts (with deterministic dry_run fallback)."""
    spoken = strip_markdown_for_speech(text)
    if not spoken:
        return b""
    if dry_run:
        return _DRY_RUN_AUDIO_BYTES

    try:
        import edge_tts  # type: ignore[import-not-found]

        communicate = edge_tts.Communicate(spoken, voice=voice)
        chunks: list[bytes] = []
        async for chunk in communicate.stream():
            if chunk.get("type") == "audio" and chunk.get("data"):
                chunks.append(bytes(chunk["data"]))
        return b"".join(chunks)
    except Exception as exc:
        logger.warning("TTS synthesis failed (voice=%s): %s", voice, exc)
        return b""


async def send_telegram_voice_reply(
    chat_id: str,
    text: str,
    settings: Any,
    *,
    dry_run: bool | None = None,
) -> dict[str, Any]:
    """Synthesize `text` into speech and send it as a Telegram voice note."""
    if not chat_id or not getattr(settings, "telegram_voice_reply_enabled", False):
        return {"ok": False, "skipped": True, "reason": "disabled"}

    bot_token = str(getattr(settings, "telegram_bot_token", "") or "").strip()
    is_dry = dry_run if dry_run is not None else (not bool(bot_token))
    voice = str(getattr(settings, "telegram_voice_name", "he-IL-HilaNeural") or "he-IL-HilaNeural")
    spoken = strip_markdown_for_speech(text)
    if not spoken:
        return {"ok": False, "skipped": True, "reason": "empty_text"}

    audio_bytes = await synthesize_speech_bytes(spoken, voice=voice, dry_run=is_dry)
    if not audio_bytes:
        return {"ok": False, "mode": "live" if not is_dry else "dry_run", "error": "tts_empty"}

    if is_dry:
        return {
            "ok": True,
            "mode": "dry_run",
            "chat_id": chat_id,
            "voice": voice,
            "bytes": len(audio_bytes),
            "spoken_preview": spoken[:120],
        }

    url = f"https://api.telegram.org/bot{bot_token}/sendAudio"
    try:
        async with httpx.AsyncClient(timeout=25.0) as client:
            resp = await client.post(
                url,
                data={
                    "chat_id": chat_id,
                    "title": "תשובה קולית — DevWorkspace Ops Crew",
                    "performer": "Ops Crew AI",
                },
                files={"audio": ("reply.mp3", audio_bytes, "audio/mpeg")},
            )
            resp.raise_for_status()
            return {
                "ok": True,
                "mode": "live",
                "chat_id": chat_id,
                "voice": voice,
                "bytes": len(audio_bytes),
            }
    except Exception as exc:
        logger.warning("Telegram sendAudio failed for chat '%s': %s", chat_id, exc)
        return {"ok": False, "mode": "live", "chat_id": chat_id, "error": str(exc)}


def build_simli_avatar_markup(mini_app_url: str) -> tuple[str, dict[str, Any] | None]:
    """Build the /avatar Telegram prompt and WebApp InlineKeyboard button when HTTPS URL is set."""
    cleaned_url = (mini_app_url or "").strip()
    if cleaned_url.startswith("https://"):
        text = (
            "🎭 **אוואטר חי (Simli + Ops Crew)**\n"
            "לחץ על הכפתור למטה כדי לפתוח את האוואטר המדבר ישירות בתוך טלגרם:"
        )
        markup = {
            "inline_keyboard": [
                [{"text": "🎭 פתח אוואטר חי (Simli)", "web_app": {"url": cleaned_url}}]
            ]
        }
        return text, markup

    text = (
        "🎭 **אוואטר חי (Simli Mini App)**\n"
        "• דף האוואטר כבר פעיל מקומית בדפדפן בכתובת: `http://localhost:8000/avatar`\n"
        "• כדי לפתוח אותו כ-Mini App בתוך טלגרם, הפעל מנהרת HTTPS (למשל `cloudflared tunnel --url http://localhost:8000`) "
        "והגדר ב-`.env` את `SIMLI_MINI_APP_URL=https://<your-url>/avatar`."
    )
    return text, None


def _extract_stream_piece(item: str | bytes | dict[str, Any]) -> tuple[str, bool]:
    """Extract (text_piece, is_complete_sentence) from an SSE chunk, JSON frame, or dict."""
    if isinstance(item, bytes):
        item = item.decode("utf-8", errors="ignore")
    if isinstance(item, dict):
        ev = str(item.get("event") or "").lower()
        data = item.get("data") if isinstance(item.get("data"), dict) else item
        if ev == "sentence" and isinstance(data.get("sentence"), str):
            return data["sentence"], True
        for key in ("text", "token", "delta", "content", "chunk", "supervisor_output"):
            val = data.get(key)
            if isinstance(val, str) and val:
                return val, False
        return "", False

    raw = str(item)
    stripped = raw.strip()
    if "data:" in raw:
        data_lines = [ln[5:].strip() for ln in raw.splitlines() if ln.startswith("data:")]
        joined = "\n".join(data_lines)
        if not joined or joined == "[DONE]":
            return "", False
        try:
            parsed = json.loads(joined)
            if isinstance(parsed, dict):
                return _extract_stream_piece(parsed)
        except json.JSONDecodeError:
            return joined, False
    if stripped.startswith("{") and stripped.endswith("}"):
        try:
            parsed = json.loads(stripped)
            if isinstance(parsed, dict):
                return _extract_stream_piece(parsed)
        except json.JSONDecodeError:
            pass
    return raw, False


async def stream_tts_sentences(
    sse_stream: AsyncIterator[str | bytes | dict[str, Any]],
    *,
    voice: str = "he-IL-HilaNeural",
    dry_run: bool = False,
) -> AsyncIterator[dict[str, Any]]:
    """Consume an SSE stream and yield synthesized TTS audio immediately after each sentence completes."""
    buffer = ""
    index = 0

    async def _emit(sentence: str) -> dict[str, Any] | None:
        nonlocal index
        spoken = strip_markdown_for_speech(sentence)
        if not spoken:
            return None
        audio = await synthesize_speech_bytes(spoken, voice=voice, dry_run=dry_run)
        chunk_out = {
            "index": index,
            "sentence": spoken,
            "audio_bytes": audio,
            "bytes": len(audio),
            "voice": voice,
            "mode": "dry_run" if dry_run else "live",
        }
        index += 1
        return chunk_out

    async for item in sse_stream:
        piece, is_sentence = _extract_stream_piece(item)
        if not piece:
            continue
        if is_sentence:
            emitted = await _emit(piece)
            if emitted is not None:
                yield emitted
            continue

        buffer += piece
        parts = _SENTENCE_BOUNDARY_RE.split(buffer)
        if len(parts) > 1:
            for finished in parts[:-1]:
                emitted = await _emit(finished)
                if emitted is not None:
                    yield emitted
            buffer = parts[-1]

    if buffer.strip():
        emitted = await _emit(buffer)
        if emitted is not None:
            yield emitted
