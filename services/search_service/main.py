import logging
from contextlib import asynccontextmanager
from typing import Any

import httpx  # noqa: F401
from fastapi import FastAPI, Query

from services.search_service.config import get_search_settings
from services.search_service.es_client import ElasticsearchIndexer
from services.search_service.indexer import (
    RRF_K,  # noqa: F401
    SpecIndexRequest,
    execute_hybrid_search,
    index_kafka_event,
)
from services.search_service.query_rewriter import QueryRewriter
from services.search_service.reranker import HybridSearchV2Response, PostRRFReranker
from shared.errors import register_error_handlers
from shared.events import ALL_TOPICS, KafkaEventBus
from shared.observability import register_observability
from shared.schemas import DomainEvent, ElasticsearchResponse
from shared.tracing import init_tracing

logger = logging.getLogger(__name__)

settings = get_search_settings()
query_rewriter = QueryRewriter()
reranker = PostRRFReranker(max_candidates=15, default_top_n=5)
es_indexer = ElasticsearchIndexer(
    base_url=settings.elasticsearch_url,
    enabled=settings.elasticsearch_enabled,
)
event_bus = KafkaEventBus(
    service_name=settings.service_name,
    bootstrap_servers=settings.kafka_bootstrap_servers,
    enabled=settings.kafka_enabled,
)


async def handle_kafka_event(topic: str, event: DomainEvent) -> None:
    """Real-time Kafka -> Elasticsearch indexer for SPEC docs and operational audit events."""
    await index_kafka_event(
        es_indexer,
        events_index=settings.events_index,
        specs_index=settings.specs_index,
        topic=topic,
        event=event,
    )


@asynccontextmanager
async def lifespan(_: FastAPI):
    await es_indexer.start()
    await event_bus.start_consumer(
        topics=ALL_TOPICS,
        group_id=settings.kafka_group_id,
        handler=handle_kafka_event,
    )
    try:
        yield
    finally:
        await event_bus.stop()
        await es_indexer.close()


app = FastAPI(
    title="DevWorkspace Search & Reporting Service",
    version="2.0.0",
    description="Elasticsearch full-text search & real-time Kafka event indexer",
    lifespan=lifespan,
)
register_error_handlers(app, settings.service_name)
register_observability(app, settings.service_name)
init_tracing(app, settings.service_name)


@app.get("/health")
def health() -> dict[str, Any]:
    return {
        "service": settings.service_name,
        "status": "ok",
        "elasticsearch_backend": es_indexer.backend_name,
        "kafka_enabled": settings.kafka_enabled,
    }


@app.post("/api/v1/search/specs/index")
async def index_spec_direct(req: SpecIndexRequest) -> dict[str, Any]:
    """Direct indexing endpoint for immediate sync alongside Kafka streaming."""
    await es_indexer.index_document(
        index=settings.specs_index,
        doc_id=req.doc_id,
        document=req.model_dump(),
    )
    return {
        "indexed": True,
        "doc_id": req.doc_id,
        "tenant_id": req.tenant_id,
        "backend": es_indexer.backend_name,
    }


@app.get("/api/v1/search/specs", response_model=ElasticsearchResponse)
async def search_specs(
    q: str = Query(..., min_length=1),
    project: str | None = None,
    tenant_id: str = Query(default="default"),
    size: int = Query(default=10, ge=1, le=50),
) -> ElasticsearchResponse:
    filters = {"project": project} if project else None
    raw_hits = await es_indexer.search(
        index=settings.specs_index,
        query=q,
        fields=["title", "content", "project"],
        filters=filters,
        size=max(size * 3, 30),
    )
    hits = [
        h for h in raw_hits if str(h.source.get("tenant_id") or "default") == tenant_id
    ][:size]
    return ElasticsearchResponse(
        query=q,
        total=len(hits),
        backend=es_indexer.backend_name,
        hits=hits,
    )


@app.get("/api/v1/search/events", response_model=ElasticsearchResponse)
async def search_events(
    q: str = Query(default="*", min_length=1),
    event_type: str | None = None,
    size: int = Query(default=20, ge=1, le=100),
) -> ElasticsearchResponse:
    filters = {"event_type": event_type} if event_type else None
    hits = await es_indexer.search(
        index=settings.events_index,
        query=q,
        fields=["event_type", "source_service", "topic", "summary"],
        filters=filters,
        size=size,
    )
    return ElasticsearchResponse(
        query=q,
        total=len(hits),
        backend=es_indexer.backend_name,
        hits=hits,
    )


@app.get("/api/v1/search/reports/summary")
async def reports_summary() -> dict[str, Any]:
    return await es_indexer.summary_counts(settings.specs_index, settings.events_index)


@app.get("/api/v1/search/hybrid", response_model=HybridSearchV2Response)
async def hybrid_search(
    q: str = Query(..., min_length=1),
    project: str | None = None,
    tenant_id: str = Query(default="default"),
    top_k: int = Query(default=5, ge=1, le=50),
) -> HybridSearchV2Response:
    """Hybrid search merging Elasticsearch lexical and ChromaDB semantic results via RRF + CRAG Reranker."""
    return await execute_hybrid_search(
        q=q,
        project=project,
        tenant_id=tenant_id,
        top_k=top_k,
        es_indexer=es_indexer,
        specs_index=settings.specs_index,
        rag_service_url=settings.rag_service_url,
        query_rewriter=query_rewriter,
        reranker=reranker,
    )
