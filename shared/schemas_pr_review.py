"""Pydantic v2 schemas for Autonomous PR & Spec-Drift Auto-Reviewer."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

PRReviewVerdict = Literal["approve", "needs_changes", "blocked_policy"]
FindingSeverity = Literal["INFO", "HIGH", "CRITICAL"]


class PRPolicyFinding(BaseModel):
    """Single deterministic policy or spec-drift finding on a Pull Request."""

    model_config = ConfigDict(extra="forbid")

    rule: Literal["frozen_legacy_app", "line_limit_exceeded", "openspec_drift"]
    severity: FindingSeverity
    file_path: str = ""
    detail: str


class PRDriftReviewReport(BaseModel):
    """Consolidated Read-Only PR review verdict (never auto-merges)."""

    model_config = ConfigDict(extra="forbid")

    ok: bool = True
    read_only: bool = True
    auto_merge: bool = False
    pr_ref: str = ""
    verdict: PRReviewVerdict = "approve"
    changed_files_count: int = 0
    findings: list[PRPolicyFinding] = Field(default_factory=list)
    summary_he: str = ""
    reviewed_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
