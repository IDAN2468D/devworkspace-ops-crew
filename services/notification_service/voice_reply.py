"""Telegram Voice Replies (TTS -> sendVoice) & Simli Mini App launcher helpers."""

from __future__ import annotations

import logging
import re
from typing import Any

import httpx

from services.notification_service.voice_streaming import (  # noqa: F401
    _SENTENCE_BOUNDARY_RE,
    _extract_stream_piece,
    stream_tts_sentences,
)
from services.notification_service.voice_summarizer import summarize_for_hebrew_voice

logger = logging.getLogger(__name__)

_URL_RE = re.compile(r"https?://\S+")
_MD_SYMBOLS_RE = re.compile(r"[*_`~#>]+")
_WHITESPACE_RE = re.compile(r"\s+")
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
    target_seconds: int | None = None,
) -> bytes:
    """Synthesize spoken MP3 audio bytes via edge-tts (with deterministic dry_run fallback)."""
    spoken = summarize_for_hebrew_voice(text, target_seconds=target_seconds).spoken_text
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
    target_sec = getattr(settings, "voice_summary_target_seconds", None)
    summary = summarize_for_hebrew_voice(text, target_seconds=target_sec)
    spoken = summary.spoken_text
    if not spoken:
        return {"ok": False, "skipped": True, "reason": "empty_text"}

    audio_bytes = await synthesize_speech_bytes(spoken, voice=voice, dry_run=is_dry, target_seconds=target_sec)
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
            "was_summarized": summary.was_summarized,
            "word_count": summary.word_count,
            "estimated_seconds": summary.estimated_seconds,
            "inline_keyboard": summary.inline_keyboard,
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
            return {"ok": True, "mode": "live", "chat_id": chat_id, "voice": voice, "bytes": len(audio_bytes)}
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
