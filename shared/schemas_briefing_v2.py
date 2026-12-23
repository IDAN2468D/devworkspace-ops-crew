"""Pydantic v2 schemas for Proactive Morning & Drive Briefing 2.0 (/briefing)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

BriefingMode = Literal["morning", "drive"]
BriefingSectionStatus = Literal["ok", "degraded", "tip"]


class BriefingSection(BaseModel):
    """Single Read-Only section within a proactive briefing report."""

    model_config = ConfigDict(extra="forbid")

    source: str = Field(..., min_length=1, max_length=60)
    title_he: str = Field(..., min_length=1, max_length=120)
    summary_he: str = Field(default="", max_length=600)
    status: BriefingSectionStatus = "ok"
    read_only: bool = True
    data: dict[str, Any] = Field(default_factory=dict)


class ProactiveBriefingReport(BaseModel):
    """Consolidated Read-Only Morning or Drive briefing report."""

    model_config = ConfigDict(extra="forbid")

    ok: bool = True
    mode: BriefingMode = "morning"
    city: str = Field(default="Rishon LeZion", min_length=1, max_length=80)
    read_only: bool = True
    degraded_sources: list[str] = Field(default_factory=list)
    sections: list[BriefingSection] = Field(default_factory=list)
    voice_script_he: str = ""
    event_published: bool = False
    generated_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
