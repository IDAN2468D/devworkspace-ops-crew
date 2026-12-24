"""Phase 26 shared schemas for Daily Memory Digest & Conflict Inbox."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field

ConflictDecision = Literal["keep_new", "keep_old", "forget"]
ConflictStatus = Literal["open", "resolved"]


class MemoryConflictItem(BaseModel):
    """Tenant-scoped open or resolved conflict between two consolidated memory facts."""

    conflict_id: str = Field(..., min_length=1, max_length=128)
    tenant_id: str = "default"
    category: str = "semantic"
    subject_key: str = ""
    old_fact_id: str = ""
    old_fact_text: str = ""
    new_fact_id: str = ""
    new_fact_text: str = ""
    status: ConflictStatus = "open"
    resolution: ConflictDecision | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    resolved_at: datetime | None = None


class MemoryConflictResolutionRequest(BaseModel):
    """Request payload to resolve a memory conflict inside a tenant boundary."""

    decision: ConflictDecision
    tenant_id: str = "default"
    role: str = "admin"
    requested_by: str = "user"
    reason: str = "conflict_inbox_review"


class MemoryConflictDigest(BaseModel):
    """Daily digest of open conflicts for a single tenant."""

    ok: bool = True
    tenant_id: str = "default"
    open_count: int = 0
    resolved_count: int = 0
    conflicts: list[MemoryConflictItem] = Field(default_factory=list)
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
