"""Pydantic v2 schemas for Zero-Trust Smart Clipboard & Context Handoff (/clip)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ClipboardAction = Literal["get", "set", "send"]
ClipboardTarget = Literal["pc", "phone", "telegram"]
ClipboardStatus = Literal["ok", "dry_run", "blocked", "empty", "failed"]

MAX_CLIPBOARD_CHARS = 8192
DEFAULT_CLIPBOARD_TTL_SECONDS = 600


class ClipboardRequest(BaseModel):
    """Inbound request for reading, writing, or relaying clipboard text."""

    model_config = ConfigDict(extra="forbid")

    action: ClipboardAction
    text: str = Field(default="", max_length=MAX_CLIPBOARD_CHARS)
    source_device: ClipboardTarget = "telegram"
    target_device: ClipboardTarget = "pc"
    dry_run: bool = False
    ttl_seconds: int = Field(default=DEFAULT_CLIPBOARD_TTL_SECONDS, ge=10, le=3600)


class ClipboardResult(BaseModel):
    """Structured result for clipboard operations (never logs raw text to Kafka)."""

    model_config = ConfigDict(extra="forbid")

    ok: bool
    action: ClipboardAction
    status: ClipboardStatus
    source_device: ClipboardTarget = "telegram"
    target_device: ClipboardTarget = "pc"
    text: str | None = None
    char_count: int = 0
    redacted: bool = False
    sha256_prefix: str = ""
    ttl_seconds: int = DEFAULT_CLIPBOARD_TTL_SECONDS
    error: str | None = None
    detail: str = ""
    event_published: bool = False
    timestamp: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())

    def to_audit_metadata(self) -> dict[str, object]:
        """Return metadata-only dict safe for Kafka audit events (no raw content)."""
        return {
            "ok": self.ok,
            "action": self.action,
            "status": self.status,
            "source_device": self.source_device,
            "target_device": self.target_device,
            "char_count": self.char_count,
            "redacted": self.redacted,
            "sha256_prefix": self.sha256_prefix,
            "ttl_seconds": self.ttl_seconds,
            "error": self.error,
            "timestamp": self.timestamp,
        }
