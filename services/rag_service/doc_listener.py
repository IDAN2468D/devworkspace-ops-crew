"""Kafka doc.ingested listener for automatic ChromaDB indexing in rag_service (Phase 20)."""

from __future__ import annotations

import logging
from typing import Any

from services.rag_service.store import DriveRAGStore
from services.rag_service.sync_tracker import IncrementalSyncTracker
from shared.events import TOPIC_RAG_DOCUMENT_INGESTED, KafkaEventBus
from shared.schemas import DomainEvent

logger = logging.getLogger(__name__)


async def handle_doc_ingested(
    _topic: str,
    event: DomainEvent | dict[str, Any],
    *,
    rag_store: DriveRAGStore,
    tracker: IncrementalSyncTracker,
    bus: KafkaEventBus | None = None,
) -> dict[str, Any]:
    """Index a redacted doc.ingested event payload into ChromaDB safely offline."""
    raw = event.model_dump(mode="python") if isinstance(event, DomainEvent) else dict(event)
    payload = raw.get("payload") if isinstance(raw.get("payload"), dict) else raw
    doc_id = str(payload.get("doc_id") or "").strip()
    content = str(payload.get("extracted_text") or "").strip()
    if not doc_id or not content:
        logger.debug("Skipping doc.ingested event missing doc_id or extracted_text")
        return {"indexed": False, "reason": "missing_doc_id_or_text", "doc_id": doc_id}

    tenant_id = str(payload.get("tenant_id") or "default").strip() or "default"
    doc_type = str(payload.get("doc_type") or "generic").strip().lower()
    title = str(payload.get("filename") or doc_id).strip()
    project = f"documents:{doc_type}"
    source_url = f"doc://{doc_id}"

    decision = tracker.check_and_update(doc_id=doc_id, content=content, tenant_id=tenant_id)
    if not decision.should_embed:
        return {"indexed": False, "reason": "unchanged", "doc_id": doc_id, "tenant_id": tenant_id, "chunks_indexed": 0}

    chunks = rag_store.upsert_document(
        doc_id=doc_id,
        title=title,
        content=content,
        project=project,
        source_url=source_url,
    )
    if bus is not None:
        await bus.publish(
            topic=TOPIC_RAG_DOCUMENT_INGESTED,
            event_type=TOPIC_RAG_DOCUMENT_INGESTED,
            key=doc_id,
            payload={
                "doc_id": doc_id,
                "title": title,
                "project": project,
                "source_url": source_url,
                "tenant_id": tenant_id,
                "doc_type": doc_type,
                "chunks_indexed": chunks,
            },
        )
    return {"indexed": True, "doc_id": doc_id, "tenant_id": tenant_id, "project": project, "chunks_indexed": chunks}
