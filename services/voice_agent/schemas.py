"""Pydantic v2 schemas for the Voice Agent microservice."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

TaskPriority = Literal["low", "medium", "high", "critical"]


class VoiceTaskDraft(BaseModel):
    """Structured task draft extracted from a live Hebrew voice conversation."""

    model_config = ConfigDict(str_strip_whitespace=True)

    title: str = Field(..., min_length=1, max_length=200)
    description: str = Field(default="", max_length=4000)
    priority: TaskPriority = Field(default="medium")
    project: str = Field(default="general", min_length=1, max_length=120)


class VoiceLaunchTokenPayload(BaseModel):
    """JWT claims for a short-lived, single-use Telegram voice launch token."""

    sub: str = Field(..., min_length=1)
    chat_id: int | str
    jti: str = Field(..., min_length=1)
    iat: int
    exp: int
    purpose: Literal["voice_launch"] = Field(default="voice_launch")


class VoiceTokenResponse(BaseModel):
    """LiveKit room join response returned by the API Gateway."""

    token: str = Field(..., min_length=1)
    room_name: str = Field(..., min_length=1)
    livekit_url: str = Field(..., min_length=1)


class TaskCreatedEvent(BaseModel):
    """Event payload emitted after a workspace task is persisted via MCP."""

    task_id: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1, max_length=200)
    description: str = Field(default="", max_length=4000)
    priority: TaskPriority = Field(default="medium")
    project: str = Field(default="general", min_length=1, max_length=120)
    source: str = Field(default="voice_webrtc")
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
