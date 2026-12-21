"""Pydantic v2 schemas for Phase 21 — Memory Consolidation Service (:8012)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field

MemoryCategory = Literal["episodic", "semantic", "procedural", "preference", "decision"]


class MemoryFact(BaseModel):
    """Consolidated long-term episodic or semantic fact scoped to a tenant."""

    id: str = Field(default_factory=lambda: f"mem_{uuid4().hex[:16]}")
    tenant_id: str = Field(default="default", min_length=1, max_length=128)
    category: MemoryCategory = "semantic"
    subject_key: str = Field(..., min_length=1, max_length=128)
    fact_text: str = Field(..., min_length=1, max_length=2000)
    confidence: float = Field(default=0.8, ge=0.0, le=1.0)
    decay_score: float = Field(default=1.0, ge=0.0, le=1.0)
    superseded_by: str | None = None
    source_ref: str = Field(default="agent_run", max_length=256)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class MemoryConsolidationBatch(BaseModel):
    """Batch of agent_runs / HITL decision events to distill into memory facts."""

    batch_id: str = Field(default_factory=lambda: f"batch_{uuid4().hex[:12]}")
    tenant_id: str = Field(default="default", min_length=1, max_length=128)
    events: list[dict[str, Any]] = Field(default_factory=list)
    min_confidence: float = Field(default=0.65, ge=0.0, le=1.0)


class MemoryConflictResolution(BaseModel):
    """Audit record emitted when a conflicting fact supersedes an older one."""

    tenant_id: str = Field(default="default", min_length=1, max_length=128)
    category: MemoryCategory
    subject_key: str
    winner_fact_id: str
    superseded_fact_id: str
    reason: str = "newer_fact_supersedes"
    resolved_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class MemoryQueryRequest(BaseModel):
    """Tenant-isolated semantic/lexical query over consolidated memory facts."""

    tenant_id: str = Field(default="default", min_length=1, max_length=128)
    query: str = Field(default="", max_length=512)
    category: MemoryCategory | None = None
    include_superseded: bool = False
    min_decay_score: float = Field(default=0.0, ge=0.0, le=1.0)
    limit: int = Field(default=20, ge=1, le=200)


class MemoryForgetRequest(BaseModel):
    """Request to purge a specific consolidated memory fact for a tenant."""

    tenant_id: str = Field(default="default", min_length=1, max_length=128)
    reason: str = Field(default="user_requested_forget", min_length=1, max_length=512)
    requested_by: str = Field(default="user", min_length=1, max_length=128)
    hitl_approval_id: str | None = None
