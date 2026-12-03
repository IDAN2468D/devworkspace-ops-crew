from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from shared.schemas import EnqueueActionRequest


class HITLActionStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXECUTED = "executed"
    FAILED = "failed"
    EXPIRED = "expired"
    UNDONE = "undone"


class HITLEnqueueRequest(EnqueueActionRequest):
    tenant_id: str = "default"
    ttl_seconds: int | None = Field(default=None, ge=1)
    idempotency_key: str | None = None
    learned_preferences: dict[str, Any] | None = None


class EditActionRequest(BaseModel):
    payload: dict[str, Any] | None = None
    summary: str | None = None
    reason: str | None = None


class UndoActionRequest(BaseModel):
    reason: str | None = None


class HITLActionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    action_id: str
    tenant_id: str = "default"
    agent_name: str
    action_type: str
    risk_level: str = "MEDIUM"
    summary: str
    payload: dict[str, Any]
    dry_run_preview: dict[str, Any] | None = None
    status: HITLActionStatus = HITLActionStatus.PENDING
    decision_note: str | None = None
    execution_result: dict[str, Any] | None = None
    idempotency_key: str | None = None
    ttl_seconds: int | None = None
    expires_at: datetime | None = None
    undone_at: datetime | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
