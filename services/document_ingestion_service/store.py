"""Document storage (PostgreSQL + InMemory fallback) and Kafka ingestion pipeline."""

from __future__ import annotations

import base64
import hashlib
import json
import logging
from typing import Any

from services.document_ingestion_service.config import MAX_FILE_BYTES
from services.document_ingestion_service.ocr_engine import (
    DeterministicMockOCREngine,
    OCREngineProtocol,
    validate_upload,
    wrap_untrusted_data,
)
from services.document_ingestion_service.parsers import parse_document
from shared.events import KafkaEventBus
from shared.events_topics import TOPIC_DOC_FAILED, TOPIC_DOC_INGESTED, TOPIC_DOC_UPLOADED
from shared.schemas_phase20 import (
    DocumentIngestionRecord,
    DocumentQueryRequest,
    DocumentUploadRequest,
)

logger = logging.getLogger(__name__)


def _matches_query(rec: DocumentIngestionRecord, req: DocumentQueryRequest) -> bool:
    if rec.tenant_id != req.tenant_id:
        return False
    if req.doc_type and rec.doc_type != req.doc_type:
        return False
    if req.vendor and req.vendor.strip().lower() not in str(rec.structured_json.get("vendor") or "").lower():
        return False
    if req.search_text:
        needle = req.search_text.strip().lower()
        hay = f"{rec.filename} {rec.extracted_text} {json.dumps(rec.structured_json, ensure_ascii=False)}".lower()
        if needle not in hay:
            return False
    total_val = rec.structured_json.get("total")
    if req.min_total is not None and (total_val is None or float(total_val) < req.min_total):
        return False
    return not (req.max_total is not None and (total_val is None or float(total_val) > req.max_total))


class InMemoryDocumentStore:
    """Tenant-isolated, SHA-256 idempotent document store for offline CI execution."""

    def __init__(self) -> None:
        self._by_id: dict[str, DocumentIngestionRecord] = {}
        self._by_hash: dict[tuple[str, str], str] = {}

    @property
    def backend(self) -> str:
        return "in_memory"

    def get_by_sha256(self, tenant_id: str, sha256: str) -> DocumentIngestionRecord | None:
        doc_id = self._by_hash.get((tenant_id, sha256))
        return self._by_id.get(doc_id) if doc_id else None

    def save(self, record: DocumentIngestionRecord) -> tuple[DocumentIngestionRecord, bool]:
        existing = self.get_by_sha256(record.tenant_id, record.sha256)
        if existing is not None:
            return existing, True
        self._by_id[record.doc_id], self._by_hash[(record.tenant_id, record.sha256)] = record, record.doc_id
        return record, False

    def get(self, doc_id: str, tenant_id: str) -> DocumentIngestionRecord | None:
        rec = self._by_id.get(doc_id)
        return rec if (rec is not None and rec.tenant_id == tenant_id) else None

    def query(self, req: DocumentQueryRequest) -> list[DocumentIngestionRecord]:
        matches = sorted((r for r in self._by_id.values() if _matches_query(r, req)), key=lambda r: r.created_at, reverse=True)
        return matches[: req.limit]

    def receipt_summary(self, tenant_id: str, vendor: str | None = None) -> dict[str, Any]:
        receipts = [r for r in self.query(DocumentQueryRequest(tenant_id=tenant_id, vendor=vendor, limit=500)) if r.doc_type in ("receipt", "invoice")]
        by_vendor: dict[str, float] = {}
        total_amount = total_vat = 0.0
        for rec in receipts:
            amt, vat = float(rec.structured_json.get("total") or 0.0), float(rec.structured_json.get("vat_amount") or 0.0)
            vnd = str(rec.structured_json.get("vendor") or "unknown")
            total_amount, total_vat, by_vendor[vnd] = total_amount + amt, total_vat + vat, round(by_vendor.get(vnd, 0.0) + amt, 2)
        currency = str(receipts[0].structured_json.get("currency") or "ILS") if receipts else "ILS"
        return {"tenant_id": tenant_id, "count": len(receipts), "total_amount": round(total_amount, 2), "total_vat": round(total_vat, 2), "currency": currency, "by_vendor": by_vendor}


class PostgresDocumentStore(InMemoryDocumentStore):
    """PostgreSQL ingested_documents adapter with automatic InMemoryDocumentStore fallback."""

    def __init__(self, database_url: str, *, enabled: bool = False) -> None:
        super().__init__()
        self.database_url = database_url
        self.enabled = enabled
        self._engine: Any = None
        if enabled and database_url:
            try:
                from sqlalchemy import create_engine

                self._engine = create_engine(database_url, pool_pre_ping=True)
            except Exception as exc:
                logger.warning("Postgres document store unavailable (%s); falling back to memory", exc)
                self._engine = None

    @property
    def backend(self) -> str:
        return "postgres" if self._engine is not None else "in_memory"

    def save(self, record: DocumentIngestionRecord) -> tuple[DocumentIngestionRecord, bool]:
        saved, dup = super().save(record)
        if not dup and self._engine is not None:
            try:
                from sqlalchemy import text

                stmt = text(
                    "INSERT INTO ingested_documents (id, tenant_id, filename, content_type, doc_type, "
                    "sha256, size_bytes, extracted_text, structured_json, source, created_at) "
                    "VALUES (:id, :tenant_id, :filename, :content_type, :doc_type, :sha256, :size_bytes, "
                    ":extracted_text, :structured_json, :source, :created_at) "
                    "ON CONFLICT (tenant_id, sha256) DO NOTHING"
                )
                with self._engine.begin() as conn:
                    conn.execute(stmt, {
                        "id": saved.doc_id, "tenant_id": saved.tenant_id, "filename": saved.filename,
                        "content_type": saved.content_type, "doc_type": saved.doc_type, "sha256": saved.sha256,
                        "size_bytes": saved.size_bytes, "extracted_text": saved.extracted_text,
                        "structured_json": json.dumps(saved.structured_json, ensure_ascii=False),
                        "source": saved.source, "created_at": saved.created_at,
                    })
            except Exception as exc:
                logger.warning("Postgres write failed (%s); retained in memory", exc)
        return saved, dup


class DocumentIngestionService:
    """Orchestrates validation, OCR, PII redaction, parsing, storage, and Kafka events."""

    def __init__(
        self, store: InMemoryDocumentStore, event_bus: KafkaEventBus,
        ocr_engine: OCREngineProtocol | None = None, *, max_file_bytes: int = MAX_FILE_BYTES,
    ) -> None:
        self.store, self.event_bus = store, event_bus
        self.ocr_engine: OCREngineProtocol = ocr_engine or DeterministicMockOCREngine()
        self.max_file_bytes = min(max(1, int(max_file_bytes)), MAX_FILE_BYTES)

    async def ingest(self, req: DocumentUploadRequest) -> tuple[DocumentIngestionRecord, bool]:
        try:
            raw_bytes = base64.b64decode(req.content_base64, validate=True)
            extension, mime = validate_upload(
                req.filename, req.content_type, raw_bytes, max_bytes=self.max_file_bytes,
            )
        except Exception as exc:
            await self.event_bus.publish(
                topic=TOPIC_DOC_FAILED, event_type=TOPIC_DOC_FAILED,
                payload={"tenant_id": req.tenant_id, "filename": req.filename, "error": str(exc)}, key=req.tenant_id,
            )
            raise

        sha256 = hashlib.sha256(raw_bytes).hexdigest()
        await self.event_bus.publish(
            topic=TOPIC_DOC_UPLOADED, event_type=TOPIC_DOC_UPLOADED,
            payload={"tenant_id": req.tenant_id, "filename": req.filename, "sha256": sha256, "size_bytes": len(raw_bytes)},
            key=sha256,
        )
        existing = self.store.get_by_sha256(req.tenant_id, sha256)
        if existing is not None:
            return existing, True

        pages = self.ocr_engine.extract_pages(
            raw_bytes, filename=req.filename, extension=extension,
            languages=req.ocr_langs, doc_type_hint=req.doc_type_hint, raw_text_override=req.raw_text_override,
        )
        extracted_text = "\n\n".join(p.raw_text for p in pages)
        masked = sorted({e for p in pages for e in p.masked_entities})
        doc_type, structured = parse_document(extracted_text, filename=req.filename, hint=req.doc_type_hint)
        record = DocumentIngestionRecord(
            tenant_id=req.tenant_id, filename=req.filename, content_type=mime, extension=extension,
            doc_type=doc_type, sha256=sha256, size_bytes=len(raw_bytes), ocr_pages=pages,
            extracted_text=extracted_text, untrusted_text=wrap_untrusted_data(extracted_text, source="document_ocr"),
            structured_json=structured, masked_entities=masked, source=req.source,
        )
        saved, duplicate = self.store.save(record)
        if not duplicate:
            await self.event_bus.publish(
                topic=TOPIC_DOC_INGESTED, event_type=TOPIC_DOC_INGESTED,
                payload=saved.model_dump(mode="json"), key=saved.doc_id,
            )
        return saved, duplicate
