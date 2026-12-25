"""Phase 35E shared Pydantic schemas for Meeting-to-Action Autopilot (#43, MCP #82)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

MeetingPriority = Literal["low", "medium", "high"]


class MeetingActionItem(BaseModel):
    owner: str = Field(..., min_length=1, max_length=120)
    task: str = Field(..., min_length=1, max_length=500)
    due_date: str = Field(default="", max_length=64)
    priority: MeetingPriority = "medium"


class MeetingAnalyzeRequest(BaseModel):
    transcript: str = Field(..., min_length=1, max_length=50000)
    title: str = Field(default="Untitled Meeting", max_length=160)
    meeting_id: str = Field(default="", max_length=64)
    participants: list[str] = Field(default_factory=list)
    tenant_id: str = Field(default="default", min_length=1, max_length=64)
    language: Literal["auto", "he", "en"] = "auto"


class MeetingSummaryRecord(BaseModel):
    meeting_id: str
    tenant_id: str = "default"
    title: str
    decisions: list[str] = Field(default_factory=list)
    action_items: list[MeetingActionItem] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    summary_he: str = ""
    injection_detected: bool = False
    untrusted_source: str = "meeting_transcript"
    read_only: bool = True
    executed: bool = False
    created_at: str = ""


class MeetingFollowupBundleRequest(BaseModel):
    meeting_id: str = Field(..., min_length=1, max_length=64)
    title: str = Field(default="", max_length=160)
    action_count: int = Field(default=0, ge=0)
    recipients: list[str] = Field(default_factory=list)
    summary_he: str = Field(default="", max_length=2000)
    tenant_id: str = Field(default="default", min_length=1, max_length=64)


__all__ = [
    "MeetingActionItem",
    "MeetingAnalyzeRequest",
    "MeetingFollowupBundleRequest",
    "MeetingPriority",
    "MeetingSummaryRecord",
]
