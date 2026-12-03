"""Sentence-level Simli Real-Time Avatar audio streamer connected to SSE output."""

from __future__ import annotations

import base64
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

import httpx

from services.notification_service.voice_reply import stream_tts_sentences

logger = logging.getLogger(__name__)

DEFAULT_SIMLI_AUDIO_ENDPOINT = "https://api.simli.ai/sendAudioChunk"


class SimliAvatarStreamer:
    """Streams sentence-level TTS audio chunks to a Simli avatar session as soon as each sentence completes."""

    def __init__(
        self,
        *,
        session_token: str = "",
        voice: str = "he-IL-HilaNeural",
        audio_endpoint: str = DEFAULT_SIMLI_AUDIO_ENDPOINT,
        dry_run: bool | None = None,
        frame_sender: Callable[[dict[str, Any]], Awaitable[bool]] | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.session_token = (session_token or "").strip()
        self.voice = voice
        self.audio_endpoint = audio_endpoint
        self.dry_run = dry_run if dry_run is not None else (not bool(self.session_token))
        self._frame_sender = frame_sender
        self._clock = clock or time.monotonic
        self.emitted_frames: list[dict[str, Any]] = []

    async def _send_frame(self, frame: dict[str, Any]) -> bool:
        if self._frame_sender is not None:
            return await self._frame_sender(frame)
        if self.dry_run:
            return True
        payload = {
            "session_token": self.session_token,
            "index": frame["index"],
            "audio_base64": base64.b64encode(frame["audio_bytes"]).decode("ascii"),
            "mime_type": "audio/mpeg",
        }
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(self.audio_endpoint, json=payload)
                resp.raise_for_status()
                return True
        except Exception as exc:
            logger.warning("Simli audio chunk dispatch failed (index=%s): %s", frame["index"], exc)
            return False

    async def stream_sse(
        self,
        sse_stream: AsyncIterator[str | bytes | dict[str, Any]],
    ) -> AsyncIterator[dict[str, Any]]:
        """Yield & dispatch Simli lip-sync audio frames immediately after each completed sentence."""
        started_at = self._clock()
        async for tts_chunk in stream_tts_sentences(
            sse_stream,
            voice=self.voice,
            dry_run=self.dry_run,
        ):
            frame: dict[str, Any] = {
                "index": tts_chunk["index"],
                "sentence": tts_chunk["sentence"],
                "audio_bytes": tts_chunk["audio_bytes"],
                "bytes": tts_chunk["bytes"],
                "voice": tts_chunk["voice"],
                "mode": "dry_run" if self.dry_run else "live",
                "elapsed_ms": round((self._clock() - started_at) * 1000.0, 2),
            }
            frame["simli_dispatched"] = await self._send_frame(frame)
            self.emitted_frames.append(frame)
            yield frame


async def stream_sse_to_simli_avatar(
    sse_stream: AsyncIterator[str | bytes | dict[str, Any]],
    *,
    session_token: str = "",
    voice: str = "he-IL-HilaNeural",
    dry_run: bool | None = None,
    frame_sender: Callable[[dict[str, Any]], Awaitable[bool]] | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """Convenience wrapper streaming SSE output into sentence-level Simli avatar frames."""
    streamer = SimliAvatarStreamer(
        session_token=session_token,
        voice=voice,
        dry_run=dry_run,
        frame_sender=frame_sender,
    )
    async for frame in streamer.stream_sse(sse_stream):
        yield frame
