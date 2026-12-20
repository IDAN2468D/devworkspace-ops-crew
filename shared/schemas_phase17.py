"""Phase 17 shared Pydantic v2 schemas for resilience, multimodal ops, and verifiable governance."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

ElicitationMode = Literal["form", "url"]
ElicitationAction = Literal["accept", "decline", "cancel"]
BudgetAction = Literal["allow", "downgrade", "halt"]
ChaosFaultType = Literal["mcp_timeout", "llm_429", "redis_disconnect", "dlq_flood"]
ProposalStatus = Literal["pending_hitl", "approved", "rejected", "discarded"]


class ElicitationRequestState(BaseModel):
    """Distributed MRTR / URL-mode elicitation state signed with HMAC-SHA256."""

    request_id: str = Field(..., min_length=1, max_length=128)
    tenant_id: str = Field(default="default", min_length=1, max_length=128)
    mode: ElicitationMode
    schema_json: dict[str, Any] | None = None
    url: str | None = None
    purpose: str = Field(default="", max_length=500)
    expires_at: datetime
    signature: str = Field(..., min_length=16, max_length=128)
    consumed: bool = False
    consumed_action: ElicitationAction | None = None


class TimeTravelForkRequest(BaseModel):
    """Request to fork an audit trace at a historical checkpoint and replay safely."""

    trace_id: str = Field(..., min_length=1, max_length=128)
    step_index: int = Field(..., ge=0)
    state_patch: dict[str, Any] = Field(default_factory=dict)
    model_override: str | None = Field(default=None, max_length=128)
    dry_run: bool = True


class TimeTravelDiffResult(BaseModel):
    """Diff output comparing an original trace checkpoint branch against a forked replay."""

    trace_id: str
    fork_id: str
    step_index: int = Field(..., ge=0)
    dry_run: bool = True
    original_model: str | None = None
    model_used: str | None = None
    original_output: str = ""
    forked_output: str = ""
    tool_calls_added: list[str] = Field(default_factory=list)
    tool_calls_removed: list[str] = Field(default_factory=list)
    token_delta: int = 0
    score_delta: float = 0.0
    state_delta: dict[str, Any] = Field(default_factory=dict)
    unified_diff: str = ""


class VisionFrameEnvelope(BaseModel):
    """Metadata envelope for an in-memory LiveKit vision frame (no raw video saved to disk)."""

    room_id: str = Field(..., min_length=1, max_length=128)
    tenant_id: str = Field(default="default", min_length=1, max_length=128)
    mime_type: str = Field(default="image/jpeg", max_length=64)
    width: int = Field(..., ge=1, le=4096)
    height: int = Field(..., ge=1, le=4096)
    timestamp_ms: int = Field(..., ge=0)
    redacted: bool = False
    size_bytes: int = Field(default=0, ge=0)
    source: Literal["screen", "camera"] = "screen"


class PromptOptimizationProposal(BaseModel):
    """HITL-gated prompt/router optimization proposal produced from shadow evals."""

    proposal_id: str = Field(..., min_length=1, max_length=128)
    agent_name: str = Field(..., min_length=1, max_length=128)
    baseline_score: float = Field(..., ge=0.0, le=1.0)
    candidate_score: float = Field(..., ge=0.0, le=1.0)
    latency_delta_ms: float = 0.0
    diff_summary: str = ""
    status: ProposalStatus = "pending_hitl"


class TenantBudgetDecision(BaseModel):
    """Per-tenant / per-run token budget enforcement decision."""

    tenant_id: str
    run_id: str
    usage_pct: float = Field(..., ge=0.0)
    action: BudgetAction
    active_model: str
    remaining_tokens: int


class ChaosFaultConfig(BaseModel):
    """Bounded chaos fault injection config (disabled by default, blocked in prod)."""

    fault_type: ChaosFaultType
    target_service: str = Field(..., min_length=1, max_length=128)
    latency_ms: int = Field(default=0, ge=0, le=30000)
    error_rate: float = Field(default=1.0, ge=0.0, le=1.0)
    ttl_seconds: int = Field(default=60, ge=1, le=300)


class GameDayScorecard(BaseModel):
    """Resilience scorecard emitted after a deterministic chaos GameDay run."""

    run_id: str
    fault_type: ChaosFaultType
    target_service: str
    resilience_score: int = Field(..., ge=0, le=100)
    mttr_ms: float = Field(..., ge=0.0)
    circuit_breaker_tripped: bool = False
    fallback_succeeded: bool = False
    zero_unhandled_exceptions: bool = True
    completed_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class SignedAuditReceipt(BaseModel):
    """Tamper-evident hash-chained and JWS-signed receipt for HIGH/CRITICAL HITL decisions."""

    receipt_id: str = Field(..., min_length=1, max_length=128)
    action_id: str = Field(..., min_length=1, max_length=128)
    prev_hash: str = Field(..., min_length=1, max_length=128)
    payload_hash: str = Field(..., min_length=64, max_length=64)
    chain_hash: str = Field(..., min_length=64, max_length=64)
    jws_signature: str = Field(..., min_length=16)
    signed_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class RemoteA2AAgentCard(BaseModel):
    """Allowlisted remote A2A peer metadata discovered via agent-card.json."""

    peer_name: str = Field(..., min_length=1, max_length=128)
    base_url: str = Field(..., min_length=1, max_length=512)
    card_url: str = Field(..., min_length=1, max_length=512)
    capabilities: list[str] = Field(default_factory=list)
    jws_verified: bool = False
    trust_domain: str = Field(default="devworkspace.local", max_length=128)
