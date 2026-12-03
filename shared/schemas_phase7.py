"""Pydantic v2 contracts for Phase 7: Autonomous Engineering & Ops Platform."""

from datetime import UTC, datetime
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field

SeverityLevel = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]
RecommendedSREAction = Literal["rollback", "open_issue", "scale", "observe"]
ReachabilityTier = Literal["internet_unauth", "internet_auth", "internal", "unused_image"]
FalsifierStatus = Literal["confirmed", "disproved", "inconclusive"]
LearningDomain = Literal["sre", "security", "finops", "workspace", "code_review"]
A2AStatus = Literal[
    "submitted",
    "working",
    "input-required",
    "auth-required",
    "completed",
    "failed",
    "canceled",
    "rejected",
]


def _utc_now() -> datetime:
    return datetime.now(UTC)


class IncidentDiagnosis(BaseModel):
    incident_id: str
    service_name: str
    severity: SeverityLevel
    root_cause_summary: str
    correlated_trace_ids: list[str] = Field(default_factory=list)
    suspect_commits: list[str] = Field(default_factory=list)
    recommended_action: RecommendedSREAction
    confidence: float = Field(ge=0.0, le=1.0)


class SecurityFindingVerdict(BaseModel):
    cve_id: str
    package_name: str
    affected_services: list[str] = Field(default_factory=list)
    reachability_tier: ReachabilityTier
    falsifier_status: FalsifierStatus
    evidence: str
    root_cause_file: str
    recommended_fix_pr: dict[str, Any] | None = None


class FinOpsAnomalyReport(BaseModel):
    tenant_id: str
    window_hours: int = Field(default=24, ge=1)
    total_cost_usd: float = Field(ge=0.0)
    baseline_cost_usd: float = Field(ge=0.0)
    cache_hit_rate: float = Field(ge=0.0, le=1.0)
    top_offending_agent: str
    recommended_policy_patch: dict[str, Any] | None = None


class LearnedInsight(BaseModel):
    learning_id: str = Field(default_factory=lambda: f"lrn_{uuid4().hex[:12]}")
    title: str
    domain: LearningDomain
    actionable_rule: str
    source_run_id: str
    approved_by: str | None = None
    tenant_id: str = "default"
    created_at: datetime = Field(default_factory=_utc_now)


class A2ATaskState(BaseModel):
    task_id: str = Field(default_factory=lambda: f"task_{uuid4().hex[:12]}")
    tenant_id: str = "default"
    status: A2AStatus = "submitted"
    hitl_action_id: str | None = None
    artifacts: list[dict[str, Any]] = Field(default_factory=list)
    updated_at: datetime = Field(default_factory=_utc_now)


class A2ATaskCreateRequest(BaseModel):
    prompt: str = Field(..., min_length=1)
    tenant_id: str = "default"
    session_id: str = "default"
    metadata: dict[str, Any] = Field(default_factory=dict)


class A2AAgentCard(BaseModel):
    name: str
    description: str
    url: str
    version: str = "7.0.0"
    protocol_version: str = "1.0.1"
    capabilities: dict[str, Any] = Field(default_factory=dict)
    skills: list[dict[str, Any]] = Field(default_factory=list)
    authentication: dict[str, Any] = Field(default_factory=dict)
    jws_signature: str | None = None


class BiTemporalEdge(BaseModel):
    source_entity: str
    relation: str
    target_entity: str
    valid_from: datetime = Field(default_factory=_utc_now)
    valid_to: datetime | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class GraphNeighborsResponse(BaseModel):
    entity: str
    as_of: datetime = Field(default_factory=_utc_now)
    edges: list[BiTemporalEdge] = Field(default_factory=list)


class AlertmanagerWebhookPayload(BaseModel):
    status: str = "firing"
    receiver: str = "ops-crew"
    alerts: list[dict[str, Any]] = Field(default_factory=list)
    common_labels: dict[str, str] = Field(default_factory=dict)
    common_annotations: dict[str, str] = Field(default_factory=dict)


class SpecDriftReport(BaseModel):
    pr_number: int | None = None
    drifted_files: list[str] = Field(default_factory=list)
    line_limit_violations: list[dict[str, Any]] = Field(default_factory=list)
    missing_spec_updates: list[str] = Field(default_factory=list)
    summary: str = ""


class ReleaseReadinessReport(BaseModel):
    version: str
    evals_passed: bool
    tests_passed: bool
    open_high_hitl: int = Field(default=0, ge=0)
    dlq_count: int = Field(default=0, ge=0)
    ready: bool = False
    release_notes: str = ""


class MeetingIntelSummary(BaseModel):
    meeting_id: str
    title: str
    decisions: list[str] = Field(default_factory=list)
    action_items: list[dict[str, Any]] = Field(default_factory=list)
    follow_up_draft: str = ""
