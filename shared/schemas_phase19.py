"""Pydantic v2 schemas for Phase 19 — Webhook Ingestion Service (:8010)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field

WebhookProvider = Literal["github", "gmail", "alertmanager", "whatsapp"]
WebhookStatus = Literal["accepted", "duplicate", "rejected"]
DLQReplayStatus = Literal["replayed", "dry_run", "not_found", "already_replayed", "error"]


class WebhookEnvelope(BaseModel):
    """Normalized envelope emitted after webhook verification and deduplication."""

    event_id: str = Field(default_factory=lambda: str(uuid4()))
    provider: WebhookProvider
    delivery_id: str = Field(..., min_length=1, max_length=256)
    event_type: str = Field(default="generic", min_length=1, max_length=128)
    tenant_id: str = Field(default="default", min_length=1, max_length=128)
    received_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    source_timestamp: int | None = None
    signature_verified: bool = False
    deduplicated: bool = False
    payload: dict[str, Any] = Field(default_factory=dict)
    untrusted_payload: str = ""
    headers: dict[str, str] = Field(default_factory=dict)


class WebhookVerifyResult(BaseModel):
    """Outcome of HMAC-SHA256 constant-time signature and anti-replay validation."""

    valid: bool
    provider: WebhookProvider
    reason: str = "ok"
    signature_header: str | None = None
    timestamp: int | None = None
    skew_seconds: int | None = None


class DLQEventRecord(BaseModel):
    """Persisted or cached representation of an ops.dlq dead-letter event."""

    event_id: str = Field(..., min_length=1, max_length=128)
    original_topic: str = Field(..., min_length=1, max_length=128)
    original_event_id: str = ""
    provider: str = "unknown"
    error: str = ""
    attempts: int = Field(default=1, ge=1)
    tenant_id: str = "default"
    replayed: bool = False
    replayed_at: datetime | None = None
    replayed_by: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    original_payload: dict[str, Any] = Field(default_factory=dict)


class DLQReplayRequest(BaseModel):
    """Admin request payload to replay a dead-letter event back to Kafka."""

    target_topic: str | None = None
    reason: str = Field(default="manual_replay", min_length=1, max_length=512)
    requested_by: str = Field(default="admin", min_length=1, max_length=128)
    tenant_id: str = Field(default="default", min_length=1, max_length=128)
    hitl_approval_id: str | None = None
    dry_run: bool = False


class DLQReplayResult(BaseModel):
    """Outcome of an ops.dlq replay operation including audit trail linkage."""

    event_id: str
    status: DLQReplayStatus
    target_topic: str = ""
    replayed_event_id: str | None = None
    audit_event_id: str | None = None
    requested_by: str = "admin"
    reason: str = ""
    replayed_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
