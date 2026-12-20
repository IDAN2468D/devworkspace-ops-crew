"""LiveKit video track detection and <=1 fps VideoFrame sampler for Gemini Live."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

logger = logging.getLogger(__name__)


def is_video_track(track: Any) -> bool:
    """Detect LiveKit video tracks across numeric enum (KIND_VIDEO=2) and string mocks."""
    kind = getattr(track, "kind", None)
    if kind is None:
        return False
    if isinstance(kind, int) and not isinstance(kind, bool):
        return kind == 2
    name = getattr(kind, "name", None)
    if isinstance(name, str) and name.lower().endswith("video"):
        return True
    s = str(kind).strip().lower()
    return s == "2" or s.endswith("video")


def build_livekit_video_sampler(vbridge: Any, *, room_id: str) -> Callable[[Any, Any], bool]:
    """Rate-limit LiveKit AgentSession video forwarding to <=max_fps and valid dimensions."""

    def _sample(frame: Any, _session: Any = None) -> bool:
        w = int(getattr(frame, "width", 0) or 0)
        h = int(getattr(frame, "height", 0) or 0)
        if not (1 <= w <= 4096 and 1 <= h <= 4096) or not vbridge.guard.allow_timestamp(room_id):
            vbridge.dropped_count += 1
            return False
        vbridge.accepted_count += 1
        if vbridge.accepted_count == 1 or vbridge.accepted_count % 50 == 0:
            logger.info(
                "Vision frame #%d forwarded to Gemini Live (room=%s, %dx%d)",
                vbridge.accepted_count,
                room_id,
                w,
                h,
            )
        return True

    return _sample
