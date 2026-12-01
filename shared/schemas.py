from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field


class ActionStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXECUTED = "executed"
    FAILED = "failed"


class UserProfile(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    user_id: str
    google_sub: str
    email: str
    name: str
    picture_url: str | None = None
    google_mcp_connected: bool = False
    created_at: datetime


class AuthTokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    is_new_user: bool
    user: UserProfile
    google_mcp_token_saved: bool


class EnqueueActionRequest(BaseModel):
    agent_name: str
    action_type: str
    summary: str
    payload: dict[str, Any]
    auto_approve: bool = False
    decision_note: str | None = None


class PendingAction(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    action_id: str
    agent_name: str
    action_type: str
    summary: str
    payload: dict[str, Any]
    status: ActionStatus = ActionStatus.PENDING
    decision_note: str | None = None
    execution_result: dict[str, Any] | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class OpsRunRequest(BaseModel):
    prompt: str = Field(
        default="הכן לי בריף בוקר מהמיילים, הדרייב (כולל חיפוש SPEC ב-RAG) ו-GitHub, והצע פעולות נדרשות.",
        description="הנחיה ל-Ops Supervisor",
    )
    session_id: str = Field(default="default", description="מזהה שיחה לזיכרון רציף")
    auto_approve: bool = Field(
        default=False,
        description="אישור וביצוע אוטומטי מיידי של פעולות כתיבה שנוצרו בריצה זו",
    )
    source: str = Field(default="api", description="מקור ההרצה (api / telegram / scheduler / webhook)")


class OpsRunResponse(BaseModel):
    supervisor_output: str
    pending_actions: list[PendingAction]
    executed_actions: list[PendingAction] = Field(default_factory=list)


class ApprovalDecision(BaseModel):
    approve: bool
    note: str | None = None


class RAGIngestRequest(BaseModel):
    doc_id: str = Field(..., examples=["drv_spec_001"])
    title: str = Field(..., examples=["DevWorkspace_SPEC_v1.md"])
    content: str = Field(..., min_length=10)
    project: str = Field(default="general", examples=["devworkspace-ops-crew"])
    source_url: str | None = None


class RAGChunk(BaseModel):
    chunk_id: str
    title: str
    project: str
    text: str
    distance: float | None = None


class RAGSearchResponse(BaseModel):
    query: str
    results: list[RAGChunk]


class SearchHit(BaseModel):
    id: str
    index: str
    score: float
    source: dict[str, Any]
    highlights: list[str] = Field(default_factory=list)


class ElasticsearchResponse(BaseModel):
    query: str
    total: int
    backend: str
    hits: list[SearchHit]


class HybridSearchHit(BaseModel):
    doc_id: str
    title: str
    project: str
    snippet: str
    rrf_score: float
    sources: list[str] = Field(default_factory=list)


class HybridSearchResponse(BaseModel):
    query: str
    total: int
    backends_used: list[str]
    hits: list[HybridSearchHit]


class GoogleTokenRefreshResponse(BaseModel):
    refreshed: bool
    expires_at: datetime
    google_mcp_token_saved: bool
    user_token_path: str


class ScheduledJob(BaseModel):
    job_id: str
    name: str
    job_type: str
    interval_minutes: int = Field(ge=1)
    cron_expression: str | None = None
    enabled: bool = True
    payload: dict[str, Any] = Field(default_factory=dict)
    last_run_at: datetime | None = None
    last_status: str | None = None
    last_result: dict[str, Any] | None = None


class CreateScheduledJobRequest(BaseModel):
    job_id: str = Field(..., min_length=2)
    name: str = Field(..., min_length=2)
    job_type: str = Field(
        ..., pattern="^(morning_brief|drive_rag_sync|ops_run|github_pr_watch)$"
    )
    interval_minutes: int = Field(default=60, ge=1)
    cron_expression: str | None = None
    enabled: bool = True
    payload: dict[str, Any] = Field(default_factory=dict)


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
