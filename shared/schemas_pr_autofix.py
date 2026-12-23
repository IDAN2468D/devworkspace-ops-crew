"""Pydantic v2 schemas for real-time GitHub PR drift webhook & autofix (MCP #55)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

PRActionKind = Literal["opened", "synchronize", "reopened"]


class PRWebhookTrigger(BaseModel):
    """Normalized GitHub pull_request webhook trigger for drift evaluation."""

    repo: str = Field(..., min_length=1, max_length=200)
    pr_number: int = Field(..., ge=1)
    action: PRActionKind = "opened"
    head_sha: str = Field(default="", max_length=64)
    head_ref: str = Field(default="", max_length=200)
    base_ref: str = Field(default="main", max_length=200)
    changed_files: list[str] = Field(default_factory=list)
    delivery_id: str = Field(default="", max_length=128)


class PRDriftCommentPayload(BaseModel):
    """Idempotent GitHub PR comment payload containing the bot marker."""

    repo: str = ""
    pr_number: int = Field(..., ge=1)
    marker: str = "<!-- openspec-drift-bot -->"
    body_markdown: str = ""
    comment_id: int | None = None
    updated_existing: bool = False


class PRSpecAutofixSuggestion(BaseModel):
    """Result of PR drift evaluation, idempotent comment, and HITL-gated spec delta."""

    ok: bool = True
    status: str = "dry_run"
    read_only: bool = True
    auto_merge: bool = False
    repo: str = ""
    pr_number: int = 0
    head_sha: str = ""
    verdict: str = "approve"
    has_drift: bool = False
    comment_marker: str = "<!-- openspec-drift-bot -->"
    comment_markdown: str = ""
    spec_delta_proposal: str = ""
    findings_count: int = 0
    hitl_required: bool = False
    posted_comment: bool = False
    event_published: bool = False
    error: str | None = None
    status_code: int = 200
