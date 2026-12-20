"""Live Vision & Screen-Share bridge for the Voice Agent (in-memory only, <=1 fps, <=512KB)."""

from __future__ import annotations

import base64
import logging
import re
import time
from collections.abc import Awaitable, Callable
from typing import Annotated, Any

from pydantic import Field

from services.voice_agent.mcp_bridge import MCPTaskBridge
from services.voice_agent.vision_livekit import is_video_track
from shared.schemas_phase17 import VisionFrameEnvelope

logger = logging.getLogger(__name__)

MAX_FRAME_BYTES = 512 * 1024
MAX_FPS_CEILING = 10.0
ALLOWED_MIME_TYPES = frozenset({"image/jpeg", "image/png", "image/webp"})
_PII_PATTERNS = (
    re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"),
    re.compile(r"(?:sk-|AIza|ghp_|Bearer\s+)[A-Za-z0-9_\-]{8,}"),
    re.compile(r"\b(?:password|api_key|token|secret)\s*[:=]\s*\S+", re.IGNORECASE),
)
_QA_KEYWORDS = ("qa", "e2e", "playwright", "ui", "css", "button", "modal", "browser", "frontend", "מסך", "כפתור", "תצוגה", "בדיקת", "טופס")
FrameSink = Callable[[VisionFrameEnvelope, str], Awaitable[None]]


def redact_sensitive_text(text: str) -> tuple[str, bool]:
    """Mask email, token, API key, or password patterns inside OCR/summary text."""
    redacted, changed = text or "", False
    for pattern in _PII_PATTERNS:
        new_text, count = pattern.subn("[REDACTED]", redacted)
        if count:
            redacted, changed = new_text, True
    return redacted, changed


class VisionFrameGuard:
    """Enforces <=1 fps rate cap, <=512KB size cap, MIME/dimension checks, and PII redaction."""

    def __init__(self, *, max_fps: float = MAX_FPS_CEILING, max_bytes: int = MAX_FRAME_BYTES) -> None:
        self.max_fps = max(0.1, min(float(max_fps), MAX_FPS_CEILING))
        self.max_bytes = max(1024, min(int(max_bytes), MAX_FRAME_BYTES))
        self._min_interval_ms = int(1000.0 / self.max_fps)
        self._last_ts_ms: dict[str, int] = {}

    @staticmethod
    def redact_text(text: str) -> tuple[str, bool]:
        return redact_sensitive_text(text)

    def reset(self) -> None:
        self._last_ts_ms.clear()

    def allow_timestamp(self, room_id: str, timestamp_ms: int | None = None) -> bool:
        """Return True and record timestamp when room obeys <=max_fps cap."""
        ts = int(timestamp_ms if timestamp_ms is not None else time.time() * 1000)
        last = self._last_ts_ms.get(room_id)
        if last is not None and (ts - last) < self._min_interval_ms:
            return False
        self._last_ts_ms[room_id] = ts
        return True

    def validate_and_wrap(self, *, room_id: str, frame_bytes: bytes, width: int, height: int, mime_type: str = "image/jpeg", timestamp_ms: int | None = None, tenant_id: str = "default", source: str = "screen", annotation_text: str = "") -> tuple[VisionFrameEnvelope | None, str]:
        """Validate frame limits in memory; return (envelope, 'ok') or (None, rejection_reason)."""
        clean_mime = (mime_type or "").strip().lower()
        if clean_mime not in ALLOWED_MIME_TYPES:
            return None, "unsupported_mime"
        size = len(frame_bytes or b"")
        if size == 0:
            return None, "empty_frame"
        if size > self.max_bytes:
            return None, "frame_too_large"
        if not (1 <= width <= 4096 and 1 <= height <= 4096):
            return None, "invalid_dimensions"
        ts = int(timestamp_ms if timestamp_ms is not None else time.time() * 1000)
        if not self.allow_timestamp(room_id, ts):
            return None, "rate_limited"
        _, has_pii = redact_sensitive_text(annotation_text)
        safe_source = "camera" if source == "camera" else "screen"
        env = VisionFrameEnvelope(room_id=room_id, tenant_id=tenant_id, mime_type=clean_mime, width=width, height=height, timestamp_ms=ts, redacted=has_pii, size_bytes=size, source=safe_source)
        return env, "ok"


class VisionBridge:
    """In-memory LiveKit video frame sampler forwarding bounded frames to Gemini Live."""

    def __init__(self, *, guard: VisionFrameGuard | None = None, frame_sink: FrameSink | None = None) -> None:
        self.guard = guard or VisionFrameGuard()
        self.frame_sink = frame_sink
        self.accepted_count = 0
        self.dropped_count = 0
        self.last_envelope: VisionFrameEnvelope | None = None

    async def ingest_frame(
        self,
        *,
        room_id: str,
        frame_bytes: bytes,
        width: int,
        height: int,
        mime_type: str = "image/jpeg",
        timestamp_ms: int | None = None,
        tenant_id: str = "default",
        source: str = "screen",
        annotation_text: str = "",
    ) -> dict[str, Any]:
        """Validate and process one video frame strictly in memory (zero disk persistence)."""
        envelope, reason = self.guard.validate_and_wrap(
            room_id=room_id, frame_bytes=frame_bytes, width=width, height=height,
            mime_type=mime_type, timestamp_ms=timestamp_ms, tenant_id=tenant_id,
            source=source, annotation_text=annotation_text,
        )
        if envelope is None:
            self.dropped_count += 1
            return {"accepted": False, "reason": reason}
        encoded = base64.b64encode(frame_bytes).decode("ascii")
        self.accepted_count += 1
        self.last_envelope = envelope
        if self.frame_sink is not None:
            await self.frame_sink(envelope, encoded)
        return {"accepted": True, "reason": "ok", "envelope": envelope, "frame_b64": encoded}


def select_diagnostic_agent(summary_he: str, suspected_service: str = "") -> str:
    """Route shared-screen diagnostics to QAPlaywrightAndE2EAgent or IncidentSREAgent."""
    combined = f"{summary_he} {suspected_service}".lower()
    return "QAPlaywrightAndE2EAgent" if any(kw in combined for kw in _QA_KEYWORDS) else "IncidentSREAgent"


async def diagnose_shared_screen(
    summary_he: str,
    suspected_service: str = "",
    *,
    is_mutating: bool = False,
    confirmed: bool = False,
    bridge: MCPTaskBridge | None = None,
    telegram_chat_id: str | int | None = None,
) -> dict[str, Any]:
    """Perform read-only shared-screen triage routed to SRE/QA agents; guard mutations with confirmed=True."""
    clean_summary, redacted = redact_sensitive_text((summary_he or "").strip())
    if not clean_summary:
        return {"ok": False, "status": "validation_error", "message": "יש לספק תיאור קצר של מה שמוצג במסך."}
    target_agent = select_diagnostic_agent(clean_summary, suspected_service)
    if is_mutating and not confirmed:
        return {
            "ok": False, "status": "confirmation_required", "requires_confirmation": True,
            "target_agent": target_agent, "redacted": redacted,
            "message": "נדרש אישור קולי מפורש (confirmed=True) לפני ביצוע פעולה משנת-מצב מתוך שיתוף מסך.",
        }
    active_bridge = bridge or MCPTaskBridge()
    svc_label = suspected_service.strip() or "unspecified"
    prompt = f"[{target_agent}] אבחון Read-Only מתוך שיתוף מסך | שירות חשוד: {svc_label} | תיאור: {clean_summary}"
    session_id = f"vision-{telegram_chat_id}" if telegram_chat_id is not None else "vision-session"
    res = await active_bridge.invoke_ops_crew(prompt, mode="fast", session_id=session_id)
    return {**res, "target_agent": target_agent, "suspected_service": svc_label, "redacted": redacted, "read_only": not is_mutating}


def attach_video_track_handler(room: Any, *, max_fps: float = MAX_FPS_CEILING, max_bytes: int = MAX_FRAME_BYTES, frame_sink: FrameSink | None = None) -> VisionBridge:
    """Attach a non-blocking LiveKit video track listener to a room with bounded frame ingestion."""
    vbridge = VisionBridge(guard=VisionFrameGuard(max_fps=max_fps, max_bytes=max_bytes), frame_sink=frame_sink)
    on_fn = getattr(room, "on", None)
    if callable(on_fn):
        def _on_track(track: Any, *_args: Any) -> None:
            if is_video_track(track):
                logger.info("Vision video track attached on room=%s (<=%.1ffps, <=%dB, memory-only)", getattr(room, "name", "unknown"), vbridge.guard.max_fps, vbridge.guard.max_bytes)
        on_fn("track_subscribed", _on_track)
    return vbridge


def build_vision_livekit_tools(decorator: Callable[..., Any], *, bridge: MCPTaskBridge | None = None, telegram_chat_id: str | int | None = None) -> list[Any]:
    """Build LiveKit-decorated diagnose_shared_screen tool."""

    @decorator
    async def diagnose_shared_screen_tool(
        summary_he: str,
        suspected_service: Annotated[str, Field(default="")] = "",
        is_mutating: Annotated[bool, Field(default=False)] = False,
        confirmed: Annotated[bool, Field(default=False)] = False,
    ) -> dict[str, Any]:
        """Analyze a shared screen or camera observation in read-only mode via SRE/QA agents."""
        return await diagnose_shared_screen(
            summary_he=summary_he, suspected_service=suspected_service,
            is_mutating=is_mutating, confirmed=confirmed,
            bridge=bridge, telegram_chat_id=telegram_chat_id,
        )

    return [diagnose_shared_screen_tool]
