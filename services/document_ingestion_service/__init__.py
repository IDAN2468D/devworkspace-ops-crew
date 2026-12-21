"""Phase 20 — Multimodal Document Ingestion & OCR microservice (:8011)."""

from services.document_ingestion_service.config import (
    ALLOWED_EXTENSIONS,
    ALLOWED_MIME_TYPES,
    MAX_FILE_BYTES,
    DocumentIngestionSettings,
    get_document_settings,
)
from services.document_ingestion_service.ocr_engine import (
    DeterministicMockOCREngine,
    PayloadTooLargeError,
    UnsupportedMediaError,
    redact_pii,
    validate_upload,
    wrap_untrusted_data,
)
from services.document_ingestion_service.parsers import (
    detect_doc_type,
    parse_contract,
    parse_document,
    parse_receipt,
)
from services.document_ingestion_service.store import (
    DocumentIngestionService,
    InMemoryDocumentStore,
    PostgresDocumentStore,
)

__all__ = [
    "ALLOWED_EXTENSIONS",
    "ALLOWED_MIME_TYPES",
    "DeterministicMockOCREngine",
    "DocumentIngestionService",
    "DocumentIngestionSettings",
    "InMemoryDocumentStore",
    "MAX_FILE_BYTES",
    "PayloadTooLargeError",
    "PostgresDocumentStore",
    "UnsupportedMediaError",
    "detect_doc_type",
    "get_document_settings",
    "parse_contract",
    "parse_document",
    "parse_receipt",
    "redact_pii",
    "validate_upload",
    "wrap_untrusted_data",
]
