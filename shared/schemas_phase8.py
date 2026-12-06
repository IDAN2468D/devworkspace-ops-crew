"""Phase 8 Pydantic v2 schemas for Personal, Business, Lifestyle Ops & WhatsApp Cloud API."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class MorningBriefSection(BaseModel):
    source: Literal["gmail", "calendar", "todoist", "monday", "slack", "whatsapp", "weather", "gmaps"]
    priority: Literal["urgent", "today", "fyi"]
    summary: str
    suggested_action: str | None = None


class MorningBriefReport(BaseModel):
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    calendar_conflicts: list[str] = Field(default_factory=list)
    weather_summary: str | None = None
    commute_alerts: list[str] = Field(default_factory=list)
    sections: list[MorningBriefSection] = Field(default_factory=list)
    voice_summary_he: str


class ReceiptAuditRecord(BaseModel):
    vendor: str
    amount: float = Field(..., ge=0.0)
    currency: str = "ILS"
    invoice_date: str
    source: Literal["gmail", "telegram_photo", "whatsapp_photo", "stripe"]
    duplicate_suspected: bool = False
    stripe_charge_id: str | None = None
    recommended_hitl_action: str | None = None


class LeadFollowUpItem(BaseModel):
    lead_name: str
    source_system: Literal["monday", "hubspot", "airtable"]
    record_id: str
    channel: Literal["gmail", "whatsapp", "slack"]
    days_silent: int = Field(..., ge=0)
    draft_message: str


class ResearchDossier(BaseModel):
    topic: str
    key_findings: list[str] = Field(default_factory=list)
    sources: list[dict[str, str]] = Field(default_factory=list)
    saved_destination: Literal["notion", "obsidian", "drive", "airtable", "chat_only"] = "chat_only"


class StayOptionComparison(BaseModel):
    listing_name: str
    nightly_price: float = Field(..., ge=0.0)
    currency: str = "ILS"
    distance_to_center_km: float | None = None
    weather_outlook: str | None = None
    listing_url: str


class SmartHomeActionProposal(BaseModel):
    entity_id: str
    action: str
    is_sensitive: bool = False
    reason: str
    params: dict[str, Any] = Field(default_factory=dict)
