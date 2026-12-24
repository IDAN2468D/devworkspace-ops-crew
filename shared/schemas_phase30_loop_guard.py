"""Phase 30B shared Pydantic schemas for Agent Loop & Denial-of-Wallet (DoW) Guard."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

LoopGuardAction = Literal["allow", "warn", "quarantine"]
RunMode = Literal["interactive", "cron"]


class LoopGuardStepInput(BaseModel):
    """Telemetry snapshot of a single agent turn, tool call, or inter-agent handoff."""

    run_id: str = Field(..., min_length=1, max_length=80)
    tenant_id: str = Field(default="default", min_length=1, max_length=64)
    agent_name: str = Field(default="OpsSupervisor", min_length=1, max_length=80)
    target_agent: str | None = Field(default=None, max_length=80)
    tool_name: str | None = Field(default=None, max_length=120)
    tool_args: dict[str, Any] = Field(default_factory=dict)
    step_usd: float = Field(default=0.0, ge=0.0, le=1000.0)
    cache_hit_ratio: float | None = Field(default=None, ge=0.0, le=1.0)
    mode: RunMode = "interactive"


class LoopGuardDecision(BaseModel):
    """Guardrail verdict returned for each evaluated agent step."""

    run_id: str
    tenant_id: str = "default"
    action: LoopGuardAction = "allow"
    reason: str = "OK"
    quarantined: bool = False
    turn_count: int = 0
    identical_tool_repeats: int = 0
    run_usd_spent: float = 0.0
    max_run_usd: float = 0.50
    cache_miss_streak: int = 0
    event_topic: str | None = None
    evaluated_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class SessionQuarantineState(BaseModel):
    """Current tracked state of a session/run inside AgentLoopGuard."""

    run_id: str
    tenant_id: str = "default"
    agent_name: str = "OpsSupervisor"
    mode: RunMode = "interactive"
    quarantined: bool = False
    quarantine_reason: str | None = None
    turn_count: int = 0
    run_usd_spent: float = 0.0
    cache_miss_streak: int = 0
    handoff_chain: list[str] = Field(default_factory=list)
    updated_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class BurnReportSummary(BaseModel):
    """Read-Only burn & quarantine summary for a tenant."""

    ok: bool = True
    read_only: bool = True
    tenant_id: str = "default"
    total_runs: int = 0
    quarantined_runs: int = 0
    total_usd: float = 0.0
    top_burn_agents: list[dict[str, Any]] = Field(default_factory=list)
    generated_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
