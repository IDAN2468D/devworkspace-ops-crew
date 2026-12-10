"""Shared domain event, cache, SSE, audit, and replay schemas."""

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field


class DomainEvent(BaseModel):
    event_id: str = Field(default_factory=lambda: str(uuid4()))
    event_type: str
    source_service: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    payload: dict[str, Any] = Field(default_factory=dict)


class CacheMetadata(BaseModel):
    cache_hit: bool = False
    similarity: float = 0.0
    ttl_seconds: int = 0
    backend: str = "memory"
    cache_key: str | None = None


class SSEEvent(BaseModel):
    event: str = Field(
        ...,
        description="SSE event type: agent_selected, tool_call, guardrail_check, hitl_enqueued, final_answer, error",
    )
    data: dict[str, Any] = Field(default_factory=dict)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    sequence: int = 0


class AuditEventRecord(BaseModel):
    event_id: str = Field(default_factory=lambda: str(uuid4()))
    topic: str
    event_type: str
    trace_id: str = ""
    tenant_id: str = "default"
    source_service: str = "unknown"
    payload: dict[str, Any] = Field(default_factory=dict)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))


class AgentRunTrace(BaseModel):
    run_id: str = Field(default_factory=lambda: f"run_{uuid4().hex[:12]}")
    trace_id: str = ""
    tenant_id: str = "default"
    session_id: str = "default"
    agent_name: str = "OpsSupervisor"
    prompt: str = ""
    output: str = ""
    tool_calls: list[str] = Field(default_factory=list)
    guardrail_blocked: bool = False
    cost_usd: float = 0.0
    latency_ms: float = 0.0
    status: str = "completed"
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class AuditAnalyticsSummary(BaseModel):
    tenant_id: str
    total_events: int = 0
    total_runs: int = 0
    total_cost_usd: float = 0.0
    cost_per_agent: dict[str, float] = Field(default_factory=dict)
    runs_per_agent: dict[str, int] = Field(default_factory=dict)
    hitl_total_decisions: int = 0
    hitl_approval_rate: float = 0.0
    hitl_rejection_rate: float = 0.0
    hitl_edit_rate: float = 0.0
    guardrail_block_count: int = 0
    error_count: int = 0
    avg_latency_ms: float = 0.0


class ReplayRequest(BaseModel):
    mode: str = Field(default="dry_run", pattern="^(dry_run|live)$")
    override_prompt: str | None = None
    override_model: str | None = None


class ReplayResult(BaseModel):
    run_id: str
    trace_id: str
    tenant_id: str
    mode: str
    prompt_used: str
    original_output: str
    replayed_output: str
    diff: str
    changed: bool
    replayed_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
