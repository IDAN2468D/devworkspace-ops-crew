"""Pydantic v2 schemas for Phase 20 — Document Ingestion Service (:8011)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field

DocumentType = Literal["receipt", "invoice", "contract", "generic"]
AllowedExtension = Literal["pdf", "png", "jpg", "webp"]


class DocumentUploadRequest(BaseModel):
    """Upload payload for POST /api/v1/documents/ingest (max 15MB decoded)."""

    filename: str = Field(..., min_length=1, max_length=256)
    content_type: str = Field(default="application/pdf", min_length=1, max_length=128)
    content_base64: str = Field(..., min_length=1)
    tenant_id: str = Field(default="default", min_length=1, max_length=128)
    doc_type_hint: DocumentType | None = None
    source: str = Field(default="api", min_length=1, max_length=64)
    ocr_langs: str = Field(default="heb+eng", min_length=2, max_length=32)
    raw_text_override: str | None = None


class OCRPageResult(BaseModel):
    """Per-page OCR output after Pre-LLM PII redaction and untrusted wrapping."""

    page_number: int = Field(..., ge=1)
    language: str = "heb+eng"
    raw_text: str = ""
    untrusted_text: str = ""
    confidence: float = Field(default=0.95, ge=0.0, le=1.0)
    masked_entities: list[str] = Field(default_factory=list)


class StructuredReceipt(BaseModel):
    """Parsed receipt or invoice fields extracted from OCR text."""

    vendor: str = "unknown"
    date: str = ""
    total: float = Field(default=0.0, ge=0.0)
    currency: str = "ILS"
    vat_amount: float = Field(default=0.0, ge=0.0)
    line_items: list[dict[str, Any]] = Field(default_factory=list)


class StructuredContract(BaseModel):
    """Parsed contract sections, parties, and tables extracted from OCR text."""

    title: str = ""
    parties: list[str] = Field(default_factory=list)
    effective_date: str = ""
    clauses: list[str] = Field(default_factory=list)
    tables: list[dict[str, Any]] = Field(default_factory=list)


class DocumentIngestionRecord(BaseModel):
    """Persisted document record with redacted OCR text and structured JSON."""

    doc_id: str = Field(default_factory=lambda: f"doc_{uuid4().hex[:16]}")
    tenant_id: str = Field(default="default", min_length=1, max_length=128)
    filename: str
    content_type: str
    extension: str
    doc_type: DocumentType = "generic"
    sha256: str = Field(..., min_length=64, max_length=64)
    size_bytes: int = Field(..., ge=0)
    ocr_pages: list[OCRPageResult] = Field(default_factory=list)
    extracted_text: str = ""
    untrusted_text: str = ""
    structured_json: dict[str, Any] = Field(default_factory=dict)
    masked_entities: list[str] = Field(default_factory=list)
    source: str = "api"
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class DocumentQueryRequest(BaseModel):
    """Tenant-scoped structured query against ingested documents."""

    tenant_id: str = Field(default="default", min_length=1, max_length=128)
    doc_type: DocumentType | None = None
    vendor: str | None = None
    search_text: str | None = None
    min_total: float | None = Field(default=None, ge=0.0)
    max_total: float | None = Field(default=None, ge=0.0)
    limit: int = Field(default=50, ge=1, le=500)
