from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from fastapi import Body, FastAPI, Header, HTTPException, Query

from services.audit_service.config import get_audit_settings
from services.audit_service.counterfactual import CounterfactualCompareRequest
from services.audit_service.hitl_feedback import HitlFeedbackLoop
from services.audit_service.ledger_signer import (
    AuditLedgerSigner,
    create_ledger_router,
    maybe_sign_and_publish,
)
from services.audit_service.mongo_store import AuditMongoStore, InMemoryAuditStore
from services.audit_service.replay import compare_trace_replay, export_eval_jsonl, replay_agent_run
from services.audit_service.time_travel import create_time_travel_router
from shared.errors import register_error_handlers
from shared.events import (
    ALL_TOPICS,
    TOPIC_HITL_ACTION_DECIDED,
    TOPIC_OPS_RUN_COMPLETED,
    KafkaEventBus,
)
from shared.observability import register_observability
from shared.schemas import (
    AgentRunTrace,
    AuditAnalyticsSummary,
    AuditEventRecord,
    DomainEvent,
    ReplayRequest,
    ReplayResult,
)
from shared.tracing import init_tracing

logger = logging.getLogger(__name__)
METRIC_EVENTS_INGESTED, METRIC_REPLAYS_TOTAL = "audit_events_ingested_total", "audit_replays_total"

settings = get_audit_settings()
store: AuditMongoStore | InMemoryAuditStore = (
    AuditMongoStore(settings.mongo_uri, settings.mongo_db_name) if settings.mongo_enabled else InMemoryAuditStore()
)
event_bus = KafkaEventBus(service_name=settings.service_name, bootstrap_servers=settings.kafka_bootstrap_servers, enabled=settings.kafka_enabled)
ledger_signer = AuditLedgerSigner(signing_key=settings.resolved_ledger_signing_key())


def _resolve_tenant(header_tenant: str | None, query_tenant: str | None = None) -> str:
    for val in (header_tenant, query_tenant):
        if val and val.strip():
            return val.strip()
    return "default"
def _project_agent_run(record: AuditEventRecord) -> AgentRunTrace:
    p = record.payload
    tel = p.get("telemetry") if isinstance(p.get("telemetry"), dict) else {}
    blocked = bool(p.get("guardrail_blocked", False))
    cost = p.get("cost_usd") if p.get("cost_usd") is not None else tel.get("estimated_cost_usd", tel.get("cost_usd", 0.0))
    lat = p.get("latency_ms")
    if lat is None:
        lat = float(tel["latency_seconds"]) * 1000.0 if "latency_seconds" in tel else tel.get("latency_ms", 0.0)
    default_agent = "FastOpsAgent" if p.get("source") in ("telegram", "telegram_scheduler") else "OpsSupervisor"
    return AgentRunTrace(
        run_id=str(p.get("run_id") or f"run_{record.event_id[:12]}"),
        trace_id=record.trace_id or str(p.get("trace_id") or record.event_id),
        tenant_id=record.tenant_id, session_id=str(p.get("session_id") or "default"),
        agent_name=str(p.get("agent_name") or default_agent), prompt=str(p.get("prompt") or ""),
        output=str(p.get("output") or p.get("supervisor_output") or p.get("summary") or ""),
        tool_calls=[str(t) for t in (p.get("tool_calls") or [])],
        guardrail_blocked=blocked, cost_usd=float(cost or 0.0), latency_ms=float(lat or 0.0),
        status=str(p.get("status") or ("blocked" if blocked else "completed")), created_at=record.timestamp,
    )


async def ingest_event(topic: str, event_data: DomainEvent | dict[str, Any]) -> AuditEventRecord:
    """Persist a Kafka event into domain_events and project agent runs into agent_runs."""
    raw = event_data.model_dump(mode="python") if isinstance(event_data, DomainEvent) else dict(event_data)
    payload = raw.get("payload") if isinstance(raw.get("payload"), dict) else {}
    tenant_id = str(raw.get("tenant_id") or payload.get("tenant_id") or "default").strip() or "default"
    trace_id = str(raw.get("trace_id") or payload.get("trace_id") or payload.get("correlation_id") or "")
    ts_raw = raw.get("timestamp")
    timestamp = datetime.fromisoformat(ts_raw) if isinstance(ts_raw, str) else (ts_raw or datetime.now(UTC))
    record = AuditEventRecord(
        event_id=str(raw.get("event_id") or uuid4()), topic=topic, event_type=str(raw.get("event_type") or topic),
        trace_id=trace_id, tenant_id=tenant_id, source_service=str(raw.get("source_service") or "unknown"),
        payload=payload, timestamp=timestamp,
    )
    await store.insert_event(record)
    metrics_registry.inc_counter(METRIC_EVENTS_INGESTED, "Total audit domain events ingested.", {"topic": topic, "tenant_id": tenant_id})
    if topic == TOPIC_OPS_RUN_COMPLETED or record.event_type.startswith("ops.run."):
        await store.upsert_agent_run(_project_agent_run(record))
    return record


async def handle_kafka_event(topic: str, event: DomainEvent) -> None:
    """Passive Kafka consumer handler (errors propagate to KafkaEventBus DLQ)."""
    await ingest_event(topic, event)
    await maybe_sign_and_publish(ledger_signer, event_bus, event.event_type or topic, str(event.payload.get("tenant_id") or "default"), event.payload)
    if topic == TOPIC_HITL_ACTION_DECIDED or event.event_type == TOPIC_HITL_ACTION_DECIDED:
        loop = HitlFeedbackLoop(store=store, event_bus=event_bus, ops_agent_service_url=settings.ops_agent_service_url)
        await loop.process_hitl_decision(topic, event)


@asynccontextmanager
async def lifespan(_: FastAPI):
    global store
    try:
        await store.connect()
    except Exception as exc:
        logger.warning("MongoDB audit store unavailable (%s); falling back to InMemoryAuditStore", exc)
        store = InMemoryAuditStore()
        await store.connect()
    await event_bus.start_consumer(topics=ALL_TOPICS, group_id=settings.audit_consumer_group, handler=handle_kafka_event)
    try:
        yield
    finally:
        await event_bus.stop()
        await store.close()


app = FastAPI(title="DevWorkspace Audit & Replay Service", version="1.0.0", lifespan=lifespan)
metrics_registry = register_observability(app, settings.service_name)
register_error_handlers(app, settings.service_name)
init_tracing(app, settings.service_name)
metrics_registry.inc_counter(METRIC_EVENTS_INGESTED, "Total audit domain events ingested.", {"topic": "init", "tenant_id": "default"}, 0.0)
metrics_registry.inc_counter(METRIC_REPLAYS_TOTAL, "Total audit time-travel replays executed.", {"mode": "dry_run", "tenant_id": "default"}, 0.0)


app.include_router(create_time_travel_router(lambda: store))
app.include_router(create_ledger_router(lambda: ledger_signer))
@app.get("/health")
def health() -> dict[str, Any]:
    kafka_status = "connected" if event_bus._consumer is not None else ("disabled" if not settings.kafka_enabled else "degraded")
    return {"service": settings.service_name, "status": "ok", "backend": store.backend, "kafka_enabled": settings.kafka_enabled, "kafka_status": kafka_status}
@app.get("/api/v1/audit/traces")
async def list_traces(
    x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"),
    tenant_id: str | None = Query(default=None), event_type: str | None = Query(default=None),
    agent_name: str | None = Query(default=None), status: str | None = Query(default=None),
    from_ts: datetime | None = Query(default=None), to_ts: datetime | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=500),
) -> dict[str, Any]:
    resolved = _resolve_tenant(x_tenant_id, tenant_id)
    events = await store.query_events(resolved, event_type=event_type, from_ts=from_ts, to_ts=to_ts, limit=limit)
    runs = await store.query_runs(resolved, agent_name=agent_name, status=status, from_ts=from_ts, to_ts=to_ts, limit=limit)
    return {"tenant_id": resolved, "events": [e.model_dump(mode="json") for e in events], "agent_runs": [r.model_dump(mode="json") for r in runs], "total_events": len(events), "total_runs": len(runs)}


@app.get("/api/v1/audit/traces/{trace_id}")
async def get_trace(trace_id: str, x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"), tenant_id: str | None = Query(default=None)) -> dict[str, Any]:
    resolved = _resolve_tenant(x_tenant_id, tenant_id)
    events, runs = await store.get_trace_timeline(resolved, trace_id)
    if not events and not runs:
        raise HTTPException(status_code=404, detail=f"Trace '{trace_id}' not found")
    timeline = sorted(
        [*[{"kind": "event", "timestamp": e.timestamp.isoformat(), "data": e.model_dump(mode="json")} for e in events],
         *[{"kind": "agent_run", "timestamp": r.created_at.isoformat(), "data": r.model_dump(mode="json")} for r in runs]],
        key=lambda item: item["timestamp"],
    )
    return {"trace_id": trace_id, "tenant_id": resolved, "events": [e.model_dump(mode="json") for e in events], "agent_runs": [r.model_dump(mode="json") for r in runs], "timeline": timeline}


@app.get("/api/v1/audit/analytics/summary", response_model=AuditAnalyticsSummary)
async def analytics_summary(x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"), tenant_id: str | None = Query(default=None)) -> AuditAnalyticsSummary:
    return await store.get_analytics_summary(_resolve_tenant(x_tenant_id, tenant_id))
@app.post("/api/v1/audit/replay/compare")
@app.post("/audit/replay/compare")
async def replay_compare(req: CounterfactualCompareRequest = Body(...), x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"), tenant_id: str | None = Query(default=None)) -> dict[str, Any]:
    resolved = _resolve_tenant(x_tenant_id, tenant_id)
    result = await compare_trace_replay(store=store, tenant_id=resolved, request=req, ops_agent_service_url=settings.ops_agent_service_url, timeout_seconds=settings.replay_timeout_seconds)
    metrics_registry.inc_counter(METRIC_REPLAYS_TOTAL, "Total audit time-travel replays executed.", {"mode": f"compare_{req.mode}", "tenant_id": resolved})
    return result


@app.post("/api/v1/audit/replay/{run_id}", response_model=ReplayResult)
async def replay_run(run_id: str, req: ReplayRequest = Body(default_factory=ReplayRequest), x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"), tenant_id: str | None = Query(default=None)) -> ReplayResult:
    resolved = _resolve_tenant(x_tenant_id, tenant_id)
    result = await replay_agent_run(store=store, tenant_id=resolved, run_id=run_id, request=req, ops_agent_service_url=settings.ops_agent_service_url, timeout_seconds=settings.replay_timeout_seconds)
    metrics_registry.inc_counter(METRIC_REPLAYS_TOTAL, "Total audit time-travel replays executed.", {"mode": req.mode, "tenant_id": resolved})
    return result


@app.post("/api/v1/audit/traces/{run_id}/export-eval")
async def export_run_eval(run_id: str, write_to_dataset: bool = Query(default=False), x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"), tenant_id: str | None = Query(default=None)) -> dict[str, Any]:
    resolved = _resolve_tenant(x_tenant_id, tenant_id)
    run = await store.get_agent_run(resolved, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"Agent run '{run_id}' not found")
    return export_eval_jsonl(run, write_to_dataset=write_to_dataset)
@app.get("/api/v1/audit/eval-candidates")
async def list_eval_candidates(x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"), tenant_id: str | None = Query(default=None), limit: int = Query(default=50, ge=1, le=500)) -> dict[str, Any]:
    resolved = _resolve_tenant(x_tenant_id, tenant_id)
    items = await store.list_eval_candidates(resolved, limit=limit)
    return {"tenant_id": resolved, "total": len(items), "candidates": items}
@app.post("/api/v1/audit/eval-candidates/export")
async def export_eval_candidates(x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"), tenant_id: str | None = Query(default=None)) -> dict[str, Any]:
    return await store.export_eval_candidates_jsonl(_resolve_tenant(x_tenant_id, tenant_id))
