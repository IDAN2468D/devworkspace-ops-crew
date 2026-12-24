"""Phase 29 shared Pydantic v2 schemas for NotebookLM v2 workspace actions (MCP #69)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

NotebookV2Action = Literal["list", "add_source", "audio", "note"]
NotebookV2WriteAction = Literal["add_source", "audio", "note"]


class NotebookSummary(BaseModel):
    """Normalized Read-Only NotebookLM notebook metadata item."""

    notebook_id: str = Field(..., min_length=1, max_length=120)
    title: str = Field(..., min_length=1, max_length=300)
    source_count: int = Field(default=0, ge=0)


class NotebookListResponse(BaseModel):
    """Read-Only list response with <untrusted_data>-wrapped notebook titles."""

    ok: bool = True
    action: Literal["list"] = "list"
    read_only: bool = True
    wrapped_untrusted: bool = True
    mode: str = "offline_fallback"
    notebooks: list[NotebookSummary] = Field(default_factory=list)
    pii_redacted: bool = True
    masked_entities: list[str] = Field(default_factory=list)
    tenant_id: str = "default"


class NotebookActionDraftRequest(BaseModel):
    """HITL-gated draft request for add_source, audio, or note in NotebookLM v2."""

    action: NotebookV2WriteAction
    notebook_id: str = Field(default="", max_length=120)
    source_url: str = Field(default="", max_length=500)
    note_text: str = Field(default="", max_length=1000)
    title: str = Field(default="", max_length=200)
    tenant_id: str = Field(default="default", min_length=1, max_length=80)


class NotebookActionDraftResponse(BaseModel):
    """Strict HITL-gated response ensuring mutating actions never execute automatically."""

    ok: bool = True
    action: NotebookV2WriteAction
    mode: str = "offline_fallback"
    notebook_id: str
    source_url: str = ""
    note_text: str = ""
    hitl_required: bool = True
    executed: bool = False
    approval_action: str
    approval_id: str = ""
    risk_level: str = "HIGH"
    allow_auto_approve: bool = False
    wrapped_untrusted: bool = True
    pii_redacted: bool = True
    masked_entities: list[str] = Field(default_factory=list)
    tenant_id: str = "default"
