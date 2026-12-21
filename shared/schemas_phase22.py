"""Pydantic v2 schemas for Phase 22 — Local PC Bridge Layer 2 (GUI & Screen Ops)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field

PCGuiActionType = Literal["focus_window", "gui_click", "gui_type_text"]
PCGuiStatus = Literal["ok", "dry_run", "blocked", "error", "killed"]


class PCWindowInfo(BaseModel):
    """Sanitized desktop window metadata returned by GET /pc/gui/windows."""

    window_id: str = Field(..., min_length=1, max_length=64)
    title: str = Field(..., max_length=256)
    process_name: str = Field(..., min_length=1, max_length=128)
    pid: int = Field(default=0, ge=0)
    x: int = 0
    y: int = 0
    width: int = Field(default=0, ge=0)
    height: int = Field(default=0, ge=0)
    allowed: bool = False
    blocked_reason: str | None = None


class PCScreenCaptureRequest(BaseModel):
    """Bounded screenshot request targeting an optional allowlisted window."""

    window_title: str | None = Field(default=None, max_length=256)
    max_width: int = Field(default=1280, ge=64, le=1920)
    max_height: int = Field(default=720, ge=64, le=1080)
    redact_pii: bool = True
    dry_run: bool = True


class PCScreenCaptureResult(BaseModel):
    """PII-redacted screen capture metadata and optional text/image returned by POST /pc/gui/screen."""

    capture_id: str = Field(default_factory=lambda: f"cap_{uuid4().hex[:12]}")
    status: PCGuiStatus = "dry_run"
    mode: str = "dry_run"
    window_title: str = ""
    width: int = Field(default=0, ge=0)
    height: int = Field(default=0, ge=0)
    image_base64: str | None = None
    extracted_text: str = ""
    pii_redacted: bool = True
    masked_entities: list[str] = Field(default_factory=list)
    captured_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class PCGuiActionRequest(BaseModel):
    """Governed GUI action request (focus, click, or type text) with dry_run=True default."""

    action_type: PCGuiActionType
    window_title: str = Field(..., min_length=1, max_length=256)
    x: int | None = Field(default=None, ge=0, le=7680)
    y: int | None = Field(default=None, ge=0, le=4320)
    text: str | None = Field(default=None, max_length=1000)
    button: Literal["left", "right", "double"] = "left"
    dry_run: bool = True
    hitl_approval_id: str | None = None
    ledger_signature: str | None = None


class PCGuiActionResult(BaseModel):
    """Result envelope emitted by POST /pc/gui/action."""

    request_id: str = Field(default_factory=lambda: f"gui_{uuid4().hex[:12]}")
    action_type: PCGuiActionType
    window_title: str
    status: PCGuiStatus
    dry_run_preview: str = ""
    masked_entities: list[str] = Field(default_factory=list)
    blocked_reason: str | None = None
    executed_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
