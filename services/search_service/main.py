import logging
from contextlib import asynccontextmanager
from typing import Any

import httpx
from fastapi import FastAPI, Query

from services.search_service.config import get_search_settings
from services.search_service.es_client import ElasticsearchIndexer
from shared.errors import register_error_handlers
from shared.events import ALL_TOPICS, TOPIC_RAG_DOCUMENT_INGESTED, KafkaEventBus
from shared.observability import register_observability
from shared.schemas import (
    DomainEvent,
    ElasticsearchResponse,
    HybridSearchHit,
    HybridSearchResponse,
    RAGIngestRequest,
)

logger = logging.getLogger(__name__)
RRF_K = 60

settings = get_search_settings()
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
    await es_indexer.index_document(
        index=settings.events_index,
        doc_id=event.event_id,
        document={
            "event_id": event.event_id,
            "topic": topic,
            "event_type": event.event_type,
            "source_service": event.source_service,
            "timestamp": event.timestamp.isoformat(),
            "summary": str(event.payload.get("summary") or event.payload.get("title") or event.event_type),
            "payload": event.payload,
        },
    )
    if topic == TOPIC_RAG_DOCUMENT_INGESTED and event.payload.get("doc_id"):
        await es_indexer.index_document(
            index=settings.specs_index,
            doc_id=str(event.payload["doc_id"]),
            document={
                "doc_id": event.payload["doc_id"],
                "title": event.payload.get("title", ""),
                "project": event.payload.get("project", "general"),
                "content": event.payload.get("content", ""),
                "source_url": event.payload.get("source_url") or "",
            },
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


@app.get("/health")
def health() -> dict[str, Any]:
    return {
        "service": settings.service_name,
        "status": "ok",
        "elasticsearch_backend": es_indexer.backend_name,
        "kafka_enabled": settings.kafka_enabled,
    }


@app.post("/api/v1/search/specs/index")
async def index_spec_direct(req: RAGIngestRequest) -> dict[str, Any]:
    """Direct indexing endpoint for immediate sync alongside Kafka streaming."""
    await es_indexer.index_document(
        index=settings.specs_index,
        doc_id=req.doc_id,
        document=req.model_dump(),
    )
    return {"indexed": True, "doc_id": req.doc_id, "backend": es_indexer.backend_name}


@app.get("/api/v1/search/specs", response_model=ElasticsearchResponse)
async def search_specs(
    q: str = Query(..., min_length=1),
    project: str | None = None,
    size: int = Query(default=10, ge=1, le=50),
) -> ElasticsearchResponse:
    filters = {"project": project} if project else None
    hits = await es_indexer.search(
        index=settings.specs_index,
        query=q,
        fields=["title", "content", "project"],
        filters=filters,
        size=size,
    )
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


@app.get("/api/v1/search/hybrid", response_model=HybridSearchResponse)
async def hybrid_search(
    q: str = Query(..., min_length=1),
    project: str | None = None,
    top_k: int = Query(default=5, ge=1, le=50),
) -> HybridSearchResponse:
    """Hybrid search merging Elasticsearch lexical results and ChromaDB RAG semantic results via RRF."""
    filters = {"project": project} if project else None
    es_hits = await es_indexer.search(
        index=settings.specs_index,
        query=q,
        fields=["title", "content", "project"],
        filters=filters,
        size=max(top_k * 2, 10),
    )
    backends_used: list[str] = ["elasticsearch"]

    rag_results: list[dict[str, Any]] = []
    rag_params: dict[str, Any] = {
        "q": q,
        "top_k": min(max(top_k * 2, 4), 10),
    }
    if project:
        rag_params["project"] = project

    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(
                f"{settings.rag_service_url.rstrip('/')}/api/v1/rag/search",
                params=rag_params,
            )
            resp.raise_for_status()
            payload = resp.json()
            rag_results = payload.get("results", [])
            backends_used.append("rag")
    except Exception as exc:
        logger.warning("RAG service unavailable during hybrid search (%s); degrading to Elasticsearch only", exc)

    merged: dict[str, dict[str, Any]] = {}

    for rank, hit in enumerate(es_hits, start=1):
        doc_id = str(hit.source.get("doc_id") or hit.id)
        title = str(hit.source.get("title") or doc_id)
        doc_project = str(hit.source.get("project") or "general")
        snippet = hit.highlights[0] if hit.highlights else str(hit.source.get("content", ""))[:300]
        score = 1.0 / (RRF_K + rank)
        merged[doc_id] = {
            "doc_id": doc_id,
            "title": title,
            "project": doc_project,
            "snippet": snippet,
            "rrf_score": score,
            "sources": ["elasticsearch"],
        }

    seen_rag_docs: set[str] = set()
    rag_rank = 0
    for chunk in rag_results:
        raw_chunk_id = str(chunk.get("chunk_id", ""))
        doc_id = raw_chunk_id.split("::chunk_")[0] if "::chunk_" in raw_chunk_id else raw_chunk_id
        if not doc_id or doc_id in seen_rag_docs:
            continue
        seen_rag_docs.add(doc_id)
        rag_rank += 1
        score = 1.0 / (RRF_K + rag_rank)
        text_snippet = str(chunk.get("text", ""))[:300]

        if doc_id in merged:
            merged[doc_id]["rrf_score"] += score
            if "rag" not in merged[doc_id]["sources"]:
                merged[doc_id]["sources"].append("rag")
            if not merged[doc_id]["snippet"] and text_snippet:
                merged[doc_id]["snippet"] = text_snippet
        else:
            merged[doc_id] = {
                "doc_id": doc_id,
                "title": str(chunk.get("title") or doc_id),
                "project": str(chunk.get("project") or "general"),
                "snippet": text_snippet,
                "rrf_score": score,
                "sources": ["rag"],
            }

    ranked = sorted(merged.values(), key=lambda item: (-item["rrf_score"], item["doc_id"]))[:top_k]
    hits = [
        HybridSearchHit(
            doc_id=item["doc_id"],
            title=item["title"],
            project=item["project"],
            snippet=item["snippet"],
            rrf_score=round(item["rrf_score"], 6),
            sources=item["sources"],
        )
        for item in ranked
    ]
    return HybridSearchResponse(
        query=q,
        total=len(hits),
        backends_used=backends_used,
        hits=hits,
    )
