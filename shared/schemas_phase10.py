"""Phase 10 shared Pydantic schemas for verified autonomy, security, and scorecards."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class MCPToolPin(BaseModel):
    server_name: str
    tool_name: str
    schema_sha256: str
    risk_flags: list[str] = Field(default_factory=list)
    approved_by: str
    pinned_at: datetime


class SandboxRunResult(BaseModel):
    run_id: str
    backend: Literal["e2b", "docker", "mock"]
    repo: str
    pr_number: int | None = None
    tests_passed: bool
    lint_passed: bool
    patch_diff: str
    logs_excerpt: str = Field(max_length=4000)
    duration_ms: int


class PlaybookStep(BaseModel):
    step_id: str
    agent_name: str
    instruction: str
    requires_hitl: bool = False
    on_failure: Literal["abort", "retry", "notify"] = "notify"


class PlaybookDAG(BaseModel):
    playbook_id: str
    tenant_id: str
    name: str
    trigger_cron: str | None = None
    trigger_topic: str | None = None
    steps: list[PlaybookStep]
    enabled: bool = True


class ServiceScorecard(BaseModel):
    service_name: str
    tier: Literal["Gold", "Silver", "Bronze", "NeedsAction"]
    score: int = Field(ge=0, le=100)
    max_file_loc: int
    open_cves: int
    test_pass_rate: float
    spec_drift_count: int
    dora_deploy_freq_weekly: float


ConsensusDomain = Literal["sre", "finance", "security", "release"]


class ConsensusVerdict(BaseModel):
    domain: ConsensusDomain
    hypothesis: str
    critic_objections: list[str] = Field(default_factory=list)
    confidence_score: float = Field(ge=0.0, le=1.0)
    approved_for_alert: bool
    evidence_refs: list[str] = Field(default_factory=list)
