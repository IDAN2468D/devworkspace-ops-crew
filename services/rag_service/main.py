from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Query

from services.rag_service.config import get_rag_settings
from services.rag_service.doc_listener import handle_doc_ingested
from services.rag_service.store import DriveRAGStore
from services.rag_service.sync_tracker import IncrementalSyncTracker
from shared.errors import register_error_handlers
from shared.events import TOPIC_RAG_DOCUMENT_INGESTED, KafkaEventBus
from shared.events_topics import TOPIC_DOC_INGESTED
from shared.observability import register_observability
from shared.schemas import RAGIngestRequest, RAGSearchResponse
from shared.tracing import get_current_traceparent, init_tracing

TOPIC_RAG_DOCUMENTS_UPDATED = "rag.documents.updated"


class RAGIngestV2Request(RAGIngestRequest):
    tenant_id: str = "default"


settings = get_rag_settings()
drive_rag_store = DriveRAGStore()
sync_tracker = IncrementalSyncTracker(
    storage_path=Path(settings.chroma_persist_dir) / "sync_tracker.json",
)
event_bus = KafkaEventBus(
    service_name=settings.service_name,
    bootstrap_servers=settings.kafka_bootstrap_servers,
    enabled=settings.kafka_enabled,
)


async def _on_doc_ingested(topic: str, event: Any) -> None:
    await handle_doc_ingested(topic, event, rag_store=drive_rag_store, tracker=sync_tracker, bus=event_bus)


@asynccontextmanager
async def lifespan(_: FastAPI):
    seeded = drive_rag_store.seed_sample_specs_if_empty()
    await event_bus.start_producer()
    await event_bus.start_consumer(topics=[TOPIC_DOC_INGESTED], group_id="rag-service-doc-group", handler=_on_doc_ingested)
    for doc in seeded:
        sync_tracker.check_and_update(doc_id=doc["doc_id"], content=doc["content"], tenant_id="default")
        await event_bus.publish(topic=TOPIC_RAG_DOCUMENT_INGESTED, event_type="rag.document.ingested", key=doc["doc_id"], payload={**doc, "tenant_id": "default"})
    try:
        yield
    finally:
        await event_bus.stop()


app = FastAPI(
    title="DevWorkspace RAG Service",
    version="2.0.0",
    description="Semantic Vector Search Microservice (ChromaDB) publishing Kafka ingestion events",
    lifespan=lifespan,
)
register_observability(app, settings.service_name)
register_error_handlers(app, settings.service_name)
init_tracing(app, settings.service_name)


@app.get("/health")
def health() -> dict[str, Any]:
    return {
        "service": settings.service_name,
        "status": "ok",
        "kafka_enabled": settings.kafka_enabled,
        "collection": settings.chroma_collection_name,
    }


def _doc_exists_in_store(doc_id: str) -> bool:
    try:
        found = drive_rag_store._collection.get(ids=[f"{doc_id}::chunk_0"])
        return bool(found and found.get("ids"))
    except Exception:
        return True


@app.post("/api/v1/rag/ingest")
async def ingest_spec_doc(req: RAGIngestV2Request) -> dict[str, Any]:
    decision = sync_tracker.check_and_update(
        doc_id=req.doc_id,
        content=req.content,
        tenant_id=req.tenant_id,
    )
    if not decision.should_embed and _doc_exists_in_store(req.doc_id):
        return {
            "doc_id": req.doc_id,
            "chunks_indexed": 0,
            "status": decision.status,
            "version": decision.record.version,
            "sha256_hash": decision.record.sha256_hash,
            "tenant_id": decision.record.tenant_id,
        }

    chunks = drive_rag_store.upsert_document(
        doc_id=req.doc_id,
        title=req.title,
        content=req.content,
        project=req.project,
        source_url=req.source_url,
    )
    await event_bus.publish(
        topic=TOPIC_RAG_DOCUMENT_INGESTED,
        event_type="rag.document.ingested",
        key=req.doc_id,
        payload={
            "doc_id": req.doc_id,
            "title": req.title,
            "content": req.content,
            "project": req.project,
            "source_url": req.source_url,
            "tenant_id": decision.record.tenant_id,
            "version": decision.record.version,
            "sha256_hash": decision.record.sha256_hash,
            "chunks_indexed": chunks,
        },
    )
    if decision.status == "updated" and decision.old_hash != decision.record.sha256_hash:
        await event_bus.publish(
            topic=TOPIC_RAG_DOCUMENTS_UPDATED,
            event_type="DOCUMENT_UPDATED",
            key=req.doc_id,
            payload={
                "event_type": "DOCUMENT_UPDATED",
                "doc_id": req.doc_id,
                "old_hash": decision.old_hash or "",
                "new_hash": decision.record.sha256_hash,
                "timestamp": datetime.now(UTC).isoformat(),
                "traceparent": get_current_traceparent(),
            },
        )
    return {
        "doc_id": req.doc_id,
        "chunks_indexed": chunks,
        "status": decision.status,
        "version": decision.record.version,
        "sha256_hash": decision.record.sha256_hash,
        "tenant_id": decision.record.tenant_id,
    }


@app.delete("/api/v1/rag/documents/{doc_id}")
async def delete_spec_doc(doc_id: str) -> dict[str, Any]:
    """Delete a document from ChromaDB and emit DOCUMENT_UPDATED for cache invalidation."""
    deleted_chunks = drive_rag_store.delete_document(doc_id)
    removed = sync_tracker.delete_record(doc_id)
    await event_bus.publish(
        topic=TOPIC_RAG_DOCUMENTS_UPDATED,
        event_type="DOCUMENT_UPDATED",
        key=doc_id,
        payload={
            "event_type": "DOCUMENT_UPDATED",
            "doc_id": doc_id,
            "old_hash": removed.sha256_hash if removed else "",
            "new_hash": "",
            "timestamp": datetime.now(UTC).isoformat(),
            "traceparent": get_current_traceparent(),
        },
    )
    return {
        "doc_id": doc_id,
        "deleted": True,
        "deleted_chunks": deleted_chunks,
    }


@app.get("/api/v1/rag/search", response_model=RAGSearchResponse)
def search_rag(
    q: str = Query(..., min_length=2),
    project: str | None = None,
    tenant_id: str = Query(default="default"),
    top_k: int = Query(default=4, ge=1, le=20),
) -> RAGSearchResponse:
    raw_results = drive_rag_store.search(
        query=q,
        top_k=max(top_k * 4, 20),
        project=project,
    )
    filtered = [
        chunk
        for chunk in raw_results
        if sync_tracker.matches_tenant(chunk.chunk_id.split("::chunk_")[0], tenant_id)
    ][:top_k]
    return RAGSearchResponse(query=q, results=filtered)
