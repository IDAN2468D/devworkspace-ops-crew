"""Sentence-level SSE streaming TTS helpers."""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator
from typing import Any

_SENTENCE_BOUNDARY_RE = re.compile(r"(?<=[.!?。؟])\s+|\n+")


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
    from services.notification_service.voice_reply import (
        strip_markdown_for_speech,
        synthesize_speech_bytes,
    )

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
