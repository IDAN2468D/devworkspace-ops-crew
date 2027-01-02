"""Pydantic v2 schemas for Smart Routines & Context Macros (/macro)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

MacroStepKind = Literal["pc_open", "pc_status", "phone_open", "weather", "il_transit", "shelter_routine"]
MacroStepStatus = Literal["dry_run", "ok", "pending_hitl", "blocked", "failed"]


class MacroStepSpec(BaseModel):
    """Single deterministic step in a Context Macro."""

    model_config = ConfigDict(extra="forbid")

    kind: MacroStepKind
    target: str = Field(default="", max_length=120)
    label: str = Field(default="", max_length=120)


class MacroDefinition(BaseModel):
    """Named multi-device context routine definition."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=40, pattern=r"^[a-z0-9_-]+$")
    description: str = Field(..., min_length=1, max_length=200)
    steps: list[MacroStepSpec] = Field(..., min_length=1, max_length=10)


class MacroStepOutcome(BaseModel):
    """Outcome of one step during dry-run preview or live execution."""

    model_config = ConfigDict(extra="forbid")

    index: int
    kind: MacroStepKind
    target: str = ""
    label: str = ""
    risk_level: Literal["READ_ONLY", "MEDIUM"] = "READ_ONLY"
    requires_hitl: bool = False
    status: MacroStepStatus
    detail: str = ""
    action_id: str | None = None
    extra: dict[str, Any] = Field(default_factory=dict)


class MacroRunReport(BaseModel):
    """Consolidated report for a macro dry-run preview or live execution."""

    model_config = ConfigDict(extra="forbid")

    ok: bool
    macro_name: str
    description: str = ""
    mode: Literal["dry_run", "live"] = "dry_run"
    requested_by: str = "telegram_user"
    tenant_id: str = "default"
    total_steps: int = 0
    succeeded: int = 0
    pending_hitl: int = 0
    blocked: int = 0
    failed: int = 0
    event_published: bool = False
    executed_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    steps: list[MacroStepOutcome] = Field(default_factory=list)
