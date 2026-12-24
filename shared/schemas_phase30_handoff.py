"""Phase 30A shared Pydantic schemas for AG-UI <-> A2A live handoffs and HITL resume."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

HandoffRiskLevel = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]
ResumeDecision = Literal["approve", "reject"]


class MCPProvenanceRecord(BaseModel):
    """Typed attribution record for an MCP tool invocation during an A2A handoff."""

    tool_name: str = Field(..., min_length=1, max_length=120)
    args_summary: dict[str, Any] = Field(default_factory=dict)
    read_only: bool = True
    duration_ms: int = Field(default=0, ge=0, le=600_000)
    invoked_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class A2AHandoffStreamRequest(BaseModel):
    """Request to stream a live A2A handoff with MCP provenance over AG-UI SSE."""

    prompt: str = Field(..., min_length=1, max_length=4000)
    source_agent: str = Field(default="OpsSupervisor", min_length=1, max_length=80)
    target_agent: str = Field(default="IncidentSREAgent", min_length=1, max_length=80)
    thread_id: str | None = None
    tenant_id: str = Field(default="default", min_length=1, max_length=64)
    risk_level: HandoffRiskLevel = "MEDIUM"
    requires_hitl: bool = False
    proposed_params: dict[str, Any] = Field(default_factory=dict)
    mcp_provenance: list[MCPProvenanceRecord] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class A2AHandoffEvent(BaseModel):
    """Structured handoff event emitted over AG-UI SSE and Kafka."""

    handoff_id: str = Field(..., min_length=1, max_length=64)
    task_id: str = Field(..., min_length=1, max_length=64)
    run_id: str = Field(..., min_length=1, max_length=64)
    thread_id: str = Field(..., min_length=1, max_length=64)
    tenant_id: str = Field(default="default", min_length=1, max_length=64)
    source_agent: str = Field(..., min_length=1, max_length=80)
    target_agent: str = Field(..., min_length=1, max_length=80)
    status: str = Field(default="working", max_length=40)
    risk_level: HandoffRiskLevel = "MEDIUM"
    hitl_action_id: str | None = None
    proposed_params: dict[str, Any] = Field(default_factory=dict)
    mcp_provenance: list[MCPProvenanceRecord] = Field(default_factory=list)
    created_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class AGUIResumeInterruptRequest(BaseModel):
    """Operator decision to edit params and resume/reject a paused input-required A2A task."""

    decision: ResumeDecision = "approve"
    hitl_approved: bool = False
    edited_params: dict[str, Any] = Field(default_factory=dict)
    note: str = Field(default="", max_length=500)


class AGUIResumeInterruptResponse(BaseModel):
    """Result of resuming or rejecting a paused A2A input-required task."""

    ok: bool = True
    resumed_task_id: str
    tenant_id: str
    status: str
    decision: ResumeDecision
    hitl_action_id: str | None = None
    edited_params_applied: dict[str, Any] = Field(default_factory=dict)
    param_diff: dict[str, dict[str, Any]] = Field(default_factory=dict)
    resumed_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
