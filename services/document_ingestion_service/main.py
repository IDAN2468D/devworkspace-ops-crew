"""FastAPI entrypoint for document_ingestion_service (Phase 20, :8011)."""

from __future__ import annotations

import binascii
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Query, Request, status

from services.document_ingestion_service.budget_sync import DEFAULT_BUDGET_STORE
from services.document_ingestion_service.config import (
    ALLOWED_EXTENSIONS,
    DocumentIngestionSettings,
    get_document_settings,
)
from services.document_ingestion_service.ocr_engine import (
    DeterministicMockOCREngine,
    OCREngineProtocol,
    PayloadTooLargeError,
    UnsupportedMediaError,
)
from services.document_ingestion_service.store import (
    DocumentIngestionService,
    InMemoryDocumentStore,
    PostgresDocumentStore,
)
from shared.errors import register_error_handlers
from shared.events import KafkaEventBus
from shared.observability import register_observability
from shared.rbac import extract_tenant_context
from shared.schemas_phase20 import DocumentQueryRequest, DocumentUploadRequest
from shared.tracing import init_tracing


def _resolve_tenant(request: Request, fallback: str, cfg: DocumentIngestionSettings) -> str:
    has_auth = bool(request.headers.get("authorization", "").strip())
    has_hdr = bool(request.headers.get("x-tenant-id", "").strip())
    if has_auth or has_hdr:
        ctx = extract_tenant_context(request, jwt_secret=cfg.jwt_secret_key or None, jwt_algorithm=cfg.jwt_algorithm)
        return ctx.tenant_id
    return (fallback or "default").strip() or "default"


def create_app(
    cfg: DocumentIngestionSettings | None = None,
    ocr_engine: OCREngineProtocol | None = None,
    store: InMemoryDocumentStore | None = None,
    bus: KafkaEventBus | None = None,
) -> FastAPI:
    """Create a configured document_ingestion_service FastAPI application."""
    svc_cfg = cfg or get_document_settings()
    svc_bus = bus or KafkaEventBus(
        service_name=svc_cfg.service_name,
        bootstrap_servers=svc_cfg.kafka_bootstrap_servers,
        enabled=svc_cfg.kafka_enabled,
    )
    svc_store: InMemoryDocumentStore = store or PostgresDocumentStore(
        svc_cfg.database_url, enabled=svc_cfg.db_enabled,
    )
    svc_ocr: OCREngineProtocol = ocr_engine or DeterministicMockOCREngine()
    pipeline = DocumentIngestionService(
        store=svc_store, event_bus=svc_bus, ocr_engine=svc_ocr, max_file_bytes=svc_cfg.doc_max_file_bytes,
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        await svc_bus.start_producer()
        try:
            yield
        finally:
            await svc_bus.stop()

    svc_app = FastAPI(
        title="DevWorkspace Document Ingestion Service",
        version="1.0.0",
        description="HE/EN OCR, PII redaction, receipt/contract parsing, and RAG event publishing (:8011).",
        lifespan=lifespan,
    )
    register_observability(svc_app, svc_cfg.service_name)
    register_error_handlers(svc_app, svc_cfg.service_name)
    init_tracing(svc_app, svc_cfg.service_name)
    svc_app.state.settings, svc_app.state.event_bus = svc_cfg, svc_bus
    svc_app.state.store, svc_app.state.pipeline = svc_store, pipeline

    @svc_app.get("/health")
    def health() -> dict[str, Any]:
        return {
            "service": svc_cfg.service_name,
            "status": "ok",
            "port": svc_cfg.document_ingestion_port,
            "backend": svc_store.backend,
            "ocr_backend": svc_cfg.doc_ocr_backend,
            "ocr_langs": svc_cfg.doc_ocr_langs,
            "max_file_bytes": svc_cfg.doc_max_file_bytes,
            "allowed_extensions": sorted(ALLOWED_EXTENSIONS),
            "kafka_enabled": svc_cfg.kafka_enabled,
        }

    @svc_app.post("/api/v1/documents/ingest")
    async def ingest_document(req: DocumentUploadRequest, request: Request) -> dict[str, Any]:
        tenant_id = _resolve_tenant(request, req.tenant_id, svc_cfg)
        scoped_req = req.model_copy(update={"tenant_id": tenant_id})
        try:
            record, duplicate = await pipeline.ingest(scoped_req)
        except PayloadTooLargeError as exc:
            raise HTTPException(status_code=status.HTTP_413_CONTENT_TOO_LARGE, detail=str(exc)) from exc
        except UnsupportedMediaError as exc:
            raise HTTPException(status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, detail=str(exc)) from exc
        except (binascii.Error, ValueError) as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        return {
            "doc_id": record.doc_id,
            "tenant_id": record.tenant_id,
            "doc_type": record.doc_type,
            "sha256": record.sha256,
            "duplicate": duplicate,
            "record": record.model_dump(mode="json"),
        }

    @svc_app.get("/api/v1/documents/{doc_id}")
    def get_document(
        doc_id: str,
        request: Request,
        x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"),
        tenant_id: str | None = Query(default=None),
    ) -> dict[str, Any]:
        resolved = _resolve_tenant(request, tenant_id or x_tenant_id or "default", svc_cfg)
        record = svc_store.get(doc_id, resolved)
        if record is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Document '{doc_id}' not found.")
        return record.model_dump(mode="json")

    @svc_app.post("/api/v1/documents/query")
    def query_documents(req: DocumentQueryRequest, request: Request) -> dict[str, Any]:
        tenant_id = _resolve_tenant(request, req.tenant_id, svc_cfg)
        scoped = req.model_copy(update={"tenant_id": tenant_id})
        docs = svc_store.query(scoped)
        return {"tenant_id": tenant_id, "count": len(docs), "documents": [d.model_dump(mode="json") for d in docs]}

    @svc_app.get("/documents/budget/summary")
    def budget_summary(
        request: Request,
        month: str | None = Query(default=None),
        x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"),
        tenant_id: str | None = Query(default=None),
    ) -> dict[str, Any]:
        resolved = _resolve_tenant(request, tenant_id or x_tenant_id or "default", svc_cfg)
        return DEFAULT_BUDGET_STORE.summary(month=month, tenant_id=resolved).model_dump(mode="json")

    return svc_app


settings = get_document_settings()
event_bus = KafkaEventBus(service_name=settings.service_name, bootstrap_servers=settings.kafka_bootstrap_servers, enabled=settings.kafka_enabled)
document_store = PostgresDocumentStore(settings.database_url, enabled=settings.db_enabled)
app = create_app(cfg=settings, store=document_store, bus=event_bus)
