"""Phase 26 shared schemas for Local Dev Environment Doctor."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field

DoctorScope = Literal["all", "ports", "env", "bridge"]
DoctorStatus = Literal["pass", "warn", "fail"]


class DoctorRemediationSuggestion(BaseModel):
    """Non-executing HITL-gated remediation proposal attached to a failing check."""

    check_name: str
    title: str
    command_hint: str = ""
    requires_hitl: bool = True
    auto_executed: bool = False
    risk_level: Literal["LOW", "MEDIUM", "HIGH"] = "MEDIUM"


class DoctorCheckItem(BaseModel):
    """Single secret-safe diagnostic check item."""

    name: str
    category: Literal["ports", "env", "bridge"]
    status: DoctorStatus
    detail: str
    metadata: dict[str, str | int | bool | list[str]] = Field(default_factory=dict)
    remediation_suggestion: DoctorRemediationSuggestion | None = None


class DoctorReport(BaseModel):
    """Sanitized DevWorkspace environment diagnostic report (zero secret values)."""

    ok: bool = True
    scope: DoctorScope = "all"
    overall_status: DoctorStatus = "pass"
    checks: list[DoctorCheckItem] = Field(default_factory=list)
    missing_keys: list[str] = Field(default_factory=list)
    empty_keys: list[str] = Field(default_factory=list)
    remediation_suggestions: list[DoctorRemediationSuggestion] = Field(default_factory=list)
    event_published: bool = False
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
