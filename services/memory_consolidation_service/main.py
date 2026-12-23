"""FastAPI entrypoint for memory_consolidation_service (Phase 21, :8012)."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any

from fastapi import Body, FastAPI, Header, HTTPException, Query, Request, status

from services.memory_consolidation_service.config import (
    MemoryConsolidationSettings,
    get_memory_settings,
)
from services.memory_consolidation_service.conflict_inbox import DEFAULT_CONFLICT_INBOX
from services.memory_consolidation_service.store import (
    ChromaSyncAdapter,
    InMemoryMemoryStore,
    MemoryConsolidationService,
    PostgresMemoryStore,
)
from shared.errors import register_error_handlers
from shared.events import KafkaEventBus
from shared.events_topics import TOPIC_HITL_ACTION_DECIDED, TOPIC_OPS_RUN_COMPLETED
from shared.observability import register_observability
from shared.rbac import extract_tenant_context
from shared.schemas import DomainEvent
from shared.schemas_memory_conflicts import MemoryConflictResolutionRequest
from shared.schemas_phase21 import (
    MemoryCategory,
    MemoryConsolidationBatch,
    MemoryForgetRequest,
    MemoryQueryRequest,
)
from shared.tracing import init_tracing


def _resolve_tenant(request: Request, fallback: str, cfg: MemoryConsolidationSettings) -> str:
    has_auth = bool(request.headers.get("authorization", "").strip())
    has_hdr = bool(request.headers.get("x-tenant-id", "").strip())
    if has_auth or has_hdr:
        ctx = extract_tenant_context(request, jwt_secret=cfg.jwt_secret_key or None, jwt_algorithm=cfg.jwt_algorithm)
        return ctx.tenant_id
    return (fallback or "default").strip() or "default"


def create_app(
    cfg: MemoryConsolidationSettings | None = None,
    store: InMemoryMemoryStore | None = None,
    bus: KafkaEventBus | None = None,
    chroma_sync: ChromaSyncAdapter | None = None,
) -> FastAPI:
    """Create a configured memory_consolidation_service FastAPI application."""
    svc_cfg = cfg or get_memory_settings()
    svc_bus = bus or KafkaEventBus(
        service_name=svc_cfg.service_name,
        bootstrap_servers=svc_cfg.kafka_bootstrap_servers,
        enabled=svc_cfg.kafka_enabled,
    )
    adapter = chroma_sync or ChromaSyncAdapter(
        enabled=svc_cfg.chroma_enabled,
        persist_dir=svc_cfg.chroma_persist_dir,
        collection_name=svc_cfg.chroma_collection_name,
    )
    svc_store: InMemoryMemoryStore = store or PostgresMemoryStore(
        svc_cfg.database_url,
        enabled=svc_cfg.db_enabled,
        half_life_days=svc_cfg.memory_decay_half_life_days,
        chroma_sync=adapter,
    )
    service = MemoryConsolidationService(
        store=svc_store, event_bus=svc_bus, min_confidence=svc_cfg.memory_min_confidence,
    )

    async def _on_domain_event(_topic: str, event: DomainEvent) -> None:
        raw = event.model_dump(mode="python")
        tenant = str(raw.get("payload", {}).get("tenant_id") or "default")
        await service.consolidate_batch(MemoryConsolidationBatch(tenant_id=tenant, events=[raw], min_confidence=svc_cfg.memory_min_confidence))

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        await svc_bus.start_producer()
        await svc_bus.start_consumer(
            topics=[TOPIC_OPS_RUN_COMPLETED, TOPIC_HITL_ACTION_DECIDED],
            group_id=svc_cfg.memory_consumer_group,
            handler=_on_domain_event,
        )
        try:
            yield
        finally:
            await svc_bus.stop()

    svc_app = FastAPI(
        title="DevWorkspace Memory Consolidation Service",
        version="1.0.0",
        description="Tenant-isolated episodic/semantic memory distillation with decay & conflict resolution (:8012).",
        lifespan=lifespan,
    )
    register_observability(svc_app, svc_cfg.service_name)
    register_error_handlers(svc_app, svc_cfg.service_name)
    init_tracing(svc_app, svc_cfg.service_name)
    svc_app.state.settings, svc_app.state.event_bus = svc_cfg, svc_bus
    svc_app.state.store, svc_app.state.service = svc_store, service

    @svc_app.get("/health")
    def health() -> dict[str, Any]:
        return {
            "service": svc_cfg.service_name, "status": "ok", "port": svc_cfg.memory_consolidation_port,
            "backend": svc_store.backend, "chroma_enabled": svc_cfg.chroma_enabled,
            "half_life_days": svc_cfg.memory_decay_half_life_days,
            "min_confidence": svc_cfg.memory_min_confidence, "kafka_enabled": svc_cfg.kafka_enabled,
        }

    @svc_app.post("/api/v1/memory/consolidate")
    async def consolidate(batch: MemoryConsolidationBatch, request: Request) -> dict[str, Any]:
        tenant_id = _resolve_tenant(request, batch.tenant_id, svc_cfg)
        return await service.consolidate_batch(batch.model_copy(update={"tenant_id": tenant_id}))

    @svc_app.post("/api/v1/memory/search")
    def search_memory(req: MemoryQueryRequest, request: Request) -> dict[str, Any]:
        tenant_id = _resolve_tenant(request, req.tenant_id, svc_cfg)
        facts = svc_store.search(req.model_copy(update={"tenant_id": tenant_id}))
        return {"tenant_id": tenant_id, "count": len(facts), "facts": [f.model_dump(mode="json") for f in facts]}

    @svc_app.get("/api/v1/memory/facts")
    def list_facts(
        request: Request,
        x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"),
        tenant_id: str | None = Query(default=None),
        category: MemoryCategory | None = Query(default=None),
        include_superseded: bool = Query(default=False),
        limit: int = Query(default=50, ge=1, le=200),
    ) -> dict[str, Any]:
        resolved = _resolve_tenant(request, tenant_id or x_tenant_id or "default", svc_cfg)
        facts = svc_store.list_facts(resolved, category=category, include_superseded=include_superseded, limit=limit)
        return {"tenant_id": resolved, "count": len(facts), "facts": [f.model_dump(mode="json") for f in facts]}

    @svc_app.delete("/api/v1/memory/facts/{fact_id}")
    async def delete_fact(
        fact_id: str,
        request: Request,
        x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"),
        tenant_id: str | None = Query(default=None),
        body: MemoryForgetRequest = Body(default_factory=MemoryForgetRequest),
    ) -> dict[str, Any]:
        resolved = _resolve_tenant(request, tenant_id or x_tenant_id or body.tenant_id or "default", svc_cfg)
        result = await service.forget_fact(fact_id, body.model_copy(update={"tenant_id": resolved}))
        if result is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Memory fact '{fact_id}' not found.")
        return result

    @svc_app.get("/memory/conflicts")
    def list_conflicts(
        request: Request,
        x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"),
        tenant_id: str | None = Query(default=None),
        include_resolved: bool = Query(default=False),
    ) -> dict[str, Any]:
        resolved = _resolve_tenant(request, tenant_id or x_tenant_id or "default", svc_cfg)
        return DEFAULT_CONFLICT_INBOX.list_conflicts(resolved, include_resolved=include_resolved).model_dump(mode="json")

    @svc_app.post("/memory/conflicts/{conflict_id}/resolve")
    def resolve_conflict_endpoint(
        conflict_id: str,
        body: MemoryConflictResolutionRequest,
        request: Request,
        x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"),
    ) -> dict[str, Any]:
        resolved = _resolve_tenant(request, body.tenant_id or x_tenant_id or "default", svc_cfg)
        item, err = DEFAULT_CONFLICT_INBOX.resolve_conflict(
            conflict_id, decision=body.decision, tenant_id=resolved,
            role=body.role, requested_by=body.requested_by,
        )
        if err and err.startswith("FORBIDDEN"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=err)
        if err == "NOT_FOUND" or item is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Conflict '{conflict_id}' not found.")
        return {"ok": True, "conflict": item.model_dump(mode="json")}

    return svc_app


settings = get_memory_settings()
event_bus = KafkaEventBus(service_name=settings.service_name, bootstrap_servers=settings.kafka_bootstrap_servers, enabled=settings.kafka_enabled)
memory_store = PostgresMemoryStore(settings.database_url, enabled=settings.db_enabled, half_life_days=settings.memory_decay_half_life_days)
app = create_app(cfg=settings, store=memory_store, bus=event_bus)
