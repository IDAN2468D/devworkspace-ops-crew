"""Phase 28 shared Pydantic v2 schemas for External MCP Trio (#66-#68)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

CalcomAction = Literal["slots", "book", "reschedule"]


class NotebookLMCitation(BaseModel):
    """Grounded Read-Only citation returned from a NotebookLM notebook."""

    source_title: str = Field(..., min_length=1, max_length=200)
    excerpt: str = Field(..., min_length=1, max_length=2000)
    notebook_id: str = Field(default="", max_length=120)


class NotebookLMQueryRequest(BaseModel):
    """Read-Only query request for NotebookLM MCP (#66)."""

    query: str = Field(..., min_length=1, max_length=500)
    notebook_id: str = Field(default="", max_length=120)
    tenant_id: str = Field(default="default", min_length=1, max_length=80)


class NotebookLMQueryResponse(BaseModel):
    """PII-redacted, <untrusted_data>-wrapped response from NotebookLM MCP (#66)."""

    ok: bool = True
    read_only: bool = True
    wrapped_untrusted: bool = True
    mode: str = "offline_fallback"
    query: str
    notebook_id: str = ""
    answer: str
    citations: list[NotebookLMCitation] = Field(default_factory=list)
    pii_redacted: bool = True
    masked_entities: list[str] = Field(default_factory=list)
    tenant_id: str = "default"


class ExaScoutRequest(BaseModel):
    """Read-Only semantic search request for Exa AI MCP (#67)."""

    query: str = Field(..., min_length=1, max_length=400)
    max_results: int = Field(default=5, ge=1, le=10)
    include_domains: list[str] = Field(default_factory=list)
    tenant_id: str = Field(default="default", min_length=1, max_length=80)


class ExaScoutHit(BaseModel):
    """Verified https:// technical citation hit from Exa AI MCP (#67)."""

    title: str = Field(..., min_length=1, max_length=240)
    url: str = Field(..., min_length=8, max_length=500)
    snippet: str = Field(..., min_length=1, max_length=2000)
    published_date: str = Field(default="", max_length=40)


class ExaScoutResponse(BaseModel):
    """Bounded, PII-redacted semantic tech search response from Exa MCP (#67)."""

    ok: bool = True
    read_only: bool = True
    wrapped_untrusted: bool = True
    mode: str = "offline_fallback"
    query: str
    hits: list[ExaScoutHit] = Field(default_factory=list)
    pii_redacted: bool = True
    masked_entities: list[str] = Field(default_factory=list)
    tenant_id: str = "default"


class CalcomSlotsRequest(BaseModel):
    """Read-Only availability request for Cal.com MCP (#68)."""

    date_from: str = Field(..., min_length=8, max_length=32)
    date_to: str = Field(..., min_length=8, max_length=32)
    event_type_slug: str = Field(default="intro-30min", min_length=1, max_length=120)
    tenant_id: str = Field(default="default", min_length=1, max_length=80)


class CalcomSlot(BaseModel):
    """Available ISO-8601 UTC slot from Cal.com."""

    start: str
    end: str
    event_type_slug: str = "intro-30min"
    timezone: str = "UTC"


class CalcomBookingDraftRequest(BaseModel):
    """HITL-gated draft request for booking or rescheduling a Cal.com meeting."""

    action: Literal["book", "reschedule"] = "book"
    slot_start: str = Field(..., min_length=10, max_length=40)
    event_type_slug: str = Field(default="intro-30min", min_length=1, max_length=120)
    attendee_name: str = Field(default="", max_length=120)
    attendee_email: str = Field(default="", max_length=180)
    attendee_phone: str = Field(default="", max_length=40)
    booking_uid: str = Field(default="", max_length=120)
    notes: str = Field(default="", max_length=1000)
    tenant_id: str = Field(default="default", min_length=1, max_length=80)


class CalcomBookingDraftResponse(BaseModel):
    """Strict HITL-gated response ensuring no external booking occurs automatically."""

    ok: bool = True
    action: Literal["book", "reschedule"]
    mode: str = "offline_fallback"
    slot_start: str
    event_type_slug: str
    hitl_required: bool = True
    booked: bool = False
    approval_action: str = "calcom_book_meeting"
    approval_id: str = ""
    risk_level: str = "HIGH"
    allow_auto_approve: bool = False
    pii_redacted: bool = True
    masked_entities: list[str] = Field(default_factory=list)
    tenant_id: str = "default"
