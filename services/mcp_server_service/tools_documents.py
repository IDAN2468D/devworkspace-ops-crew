"""Phase 20: MCP Gateway tools & HTTP/In-Memory clients for document_ingestion_service (:8011)."""

from __future__ import annotations

import base64
import binascii
import hashlib
import os
import re
from typing import Any, Protocol
from uuid import uuid4

import httpx

from shared.schemas_phase20 import (
    DocumentIngestionRecord,
    DocumentQueryRequest,
    DocumentUploadRequest,
)

ALLOWED_DOC_EXTENSIONS: frozenset[str] = frozenset({"pdf", "png", "jpg", "webp"})
MAX_DOC_FILE_BYTES = 15 * 1024 * 1024
_PII_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("API_KEY", re.compile(r"\b(AIza[0-9A-Za-z\-_]{20,}|sk-[0-9A-Za-z]{20,}|ghp_[0-9A-Za-z]{20,})\b")),
    ("BEARER_TOKEN", re.compile(r"Bearer\s+[A-Za-z0-9\-._~+/]+=*", re.I)),
    ("CREDIT_CARD", re.compile(r"\b(?:\d[ -]*?){13,16}\b")),
    ("IL_PHONE", re.compile(r"\b05\d[-]?\d{7}\b")),
    ("SSN_OR_ID", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
)


def _validate_extension(filename: str) -> str:
    clean = (filename or "").strip()
    if not clean or "/" in clean or "\\" in clean or ".." in clean or "." not in clean:
        raise ValueError("Invalid filename or missing extension.")
    ext = clean.rsplit(".", 1)[-1].lower()
    if ext not in ALLOWED_DOC_EXTENSIONS:
        raise ValueError(f"Unsupported extension '.{ext}'; allowed: {sorted(ALLOWED_DOC_EXTENSIONS)}.")
    return ext


def _decode_payload(content_base64: str) -> bytes:
    compact = (content_base64 or "").strip()
    if not compact:
        raise ValueError("content_base64 cannot be empty.")
    try:
        raw = base64.b64decode(compact, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("Invalid base64 document content.") from exc
    if not raw or len(raw) > MAX_DOC_FILE_BYTES:
        raise ValueError(f"Document must be 1..{MAX_DOC_FILE_BYTES} bytes.")
    return raw


def _redact_and_wrap(text: str, source: str) -> tuple[str, str, list[str]]:
    masked, entities = text or "", []
    for label, pattern in _PII_PATTERNS:
        if pattern.search(masked):
            masked, entities = pattern.sub(f"[REDACTED_{label}]", masked), [*entities, label]
    safe_src = re.sub(r"[^a-zA-Z0-9_.:-]", "_", source) or "document"
    escaped = re.sub(r"</\s*untrusted_data\s*>", "&lt;/untrusted_data&gt;", masked, flags=re.I)
    return masked, f'<untrusted_data source="{safe_src}">\n{escaped}\n</untrusted_data>', entities


def _summarize_receipts(records: list[DocumentIngestionRecord], tenant_id: str) -> dict[str, Any]:
    receipts = [r for r in records if r.tenant_id == tenant_id and r.doc_type in ("receipt", "invoice")]
    total_spend, total_vat, by_vendor, items, currency = 0.0, 0.0, {}, [], "ILS"
    for rec in receipts:
        sj = rec.structured_json or {}
        vendor, amt, vat = str(sj.get("vendor") or "unknown"), float(sj.get("total") or 0.0), float(sj.get("vat_amount") or 0.0)
        currency = str(sj.get("currency") or currency)
        total_spend, total_vat = total_spend + amt, total_vat + vat
        by_vendor[vendor] = round(by_vendor.get(vendor, 0.0) + amt, 2)
        items.append({"doc_id": rec.doc_id, "vendor": vendor, "date": str(sj.get("date") or ""), "total": amt, "currency": currency, "vat_amount": vat})
    return {"tenant_id": tenant_id, "receipt_count": len(receipts), "currency": currency, "total_spend": round(total_spend, 2), "total_vat": round(total_vat, 2), "by_vendor": by_vendor, "receipts": items}


class DocumentClientProtocol(Protocol):
    async def ingest(self, request: DocumentUploadRequest) -> dict[str, Any]: ...
    async def query(self, request: DocumentQueryRequest) -> dict[str, Any]: ...
    async def receipt_summary(self, request: DocumentQueryRequest) -> dict[str, Any]: ...


class InMemoryDocumentIngestionClient:
    """Offline deterministic document client enforcing 15MB cap, allowlist, PII redaction, and tenant isolation."""

    def __init__(self, records: list[DocumentIngestionRecord] | None = None) -> None:
        seed = records if records is not None else [DocumentIngestionRecord(
            doc_id="doc-sample-001", tenant_id="default", filename="shufersal_receipt.pdf",
            content_type="application/pdf", extension="pdf", doc_type="receipt",
            sha256=hashlib.sha256(b"sample-receipt-001").hexdigest(), size_bytes=1024,
            extracted_text="Shufersal receipt total 142.50 ILS VAT 21.74",
            untrusted_text='<untrusted_data source="doc:doc-sample-001">\nShufersal receipt total 142.50 ILS VAT 21.74\n</untrusted_data>',
            structured_json={"vendor": "Shufersal", "date": "2026-12-01", "total": 142.5, "currency": "ILS", "vat_amount": 21.74, "line_items": []},
            source="seed",
        )]
        self.records: dict[str, DocumentIngestionRecord] = {r.doc_id: r.model_copy(deep=True) for r in seed}

    async def ingest(self, request: DocumentUploadRequest) -> dict[str, Any]:
        ext, raw = _validate_extension(request.filename), _decode_payload(request.content_base64)
        digest = hashlib.sha256(raw).hexdigest()
        for existing in self.records.values():
            if existing.tenant_id == request.tenant_id and existing.sha256 == digest:
                return {"doc_id": existing.doc_id, "tenant_id": existing.tenant_id, "doc_type": existing.doc_type, "sha256": digest, "duplicate": True, "record": existing.model_dump(mode="json"), "mode": "in_memory_fallback"}
        doc_id = f"doc_{uuid4().hex[:10]}"
        redacted, wrapped, entities = _redact_and_wrap(request.raw_text_override or f"OCR ({request.ocr_langs}): {request.filename}", f"doc:{doc_id}")
        doc_type = request.doc_type_hint or ("receipt" if "receipt" in request.filename.lower() or "קבלה" in request.filename else "generic")
        total_match = re.search(r"(?:total|סה\"?כ)[:\s]*(\d+(?:\.\d{1,2})?)", redacted, re.I)
        structured = {"vendor": "unknown", "date": "", "total": float(total_match.group(1)) if total_match else 0.0, "currency": "ILS", "vat_amount": 0.0, "line_items": []} if doc_type in ("receipt", "invoice") else {"title": request.filename, "clauses": [], "parties": [], "tables": []}
        rec = DocumentIngestionRecord(
            doc_id=doc_id, tenant_id=request.tenant_id, filename=request.filename, content_type=request.content_type,
            extension=ext, doc_type=doc_type, sha256=digest, size_bytes=len(raw), extracted_text=redacted,
            untrusted_text=wrapped, structured_json=structured, masked_entities=entities, source=request.source,
        )
        self.records[doc_id] = rec
        return {"doc_id": doc_id, "tenant_id": rec.tenant_id, "doc_type": doc_type, "sha256": digest, "duplicate": False, "record": rec.model_dump(mode="json"), "mode": "in_memory_fallback"}

    def _filter(self, request: DocumentQueryRequest) -> list[DocumentIngestionRecord]:
        clamped, q_text, q_vendor = max(1, min(int(request.limit), 200)), (request.search_text or "").strip().lower(), (request.vendor or "").strip().lower()
        out: list[DocumentIngestionRecord] = []
        for rec in self.records.values():
            sj = rec.structured_json or {}
            amt = float(sj.get("total") or 0.0)
            if (rec.tenant_id != request.tenant_id or (request.doc_type and rec.doc_type != request.doc_type)
                or (q_vendor and q_vendor not in str(sj.get("vendor") or "").lower())
                or (q_text and q_text not in rec.extracted_text.lower() and q_text not in rec.filename.lower())
                or (request.min_total is not None and amt < request.min_total) or (request.max_total is not None and amt > request.max_total)):
                continue
            out.append(rec)
        return out[:clamped]

    async def query(self, request: DocumentQueryRequest) -> dict[str, Any]:
        items = self._filter(request)
        return {"tenant_id": request.tenant_id, "count": len(items), "documents": [r.model_dump(mode="json") for r in items], "mode": "in_memory_fallback"}

    async def receipt_summary(self, request: DocumentQueryRequest) -> dict[str, Any]:
        return {**_summarize_receipts(self._filter(request), request.tenant_id), "mode": "in_memory_fallback"}


class DocumentIngestionClient:
    """Async HTTP client talking to document_ingestion_service (:8011)."""

    def __init__(self, base_url: str, timeout_seconds: float = 20.0) -> None:
        self.base_url, self.timeout_seconds = base_url.rstrip("/"), timeout_seconds

    async def ingest(self, request: DocumentUploadRequest) -> dict[str, Any]:
        _validate_extension(request.filename)
        _decode_payload(request.content_base64)
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            resp = await client.post(f"{self.base_url}/api/v1/documents/ingest", json=request.model_dump(mode="json"), headers={"X-Tenant-ID": request.tenant_id})
            resp.raise_for_status()
            return resp.json()

    async def query(self, request: DocumentQueryRequest) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            resp = await client.post(f"{self.base_url}/api/v1/documents/query", json=request.model_dump(mode="json"), headers={"X-Tenant-ID": request.tenant_id})
            resp.raise_for_status()
            return resp.json()

    async def receipt_summary(self, request: DocumentQueryRequest) -> dict[str, Any]:
        data = await self.query(request.model_copy(update={"doc_type": request.doc_type or "receipt"}))
        return _summarize_receipts([DocumentIngestionRecord.model_validate(d) for d in (data.get("documents") or [])], request.tenant_id)


def get_document_ingestion_client() -> DocumentClientProtocol:
    enabled = os.getenv("DOCUMENT_INGESTION_ENABLED", "false").strip().lower() in {"1", "true", "yes"}
    url = os.getenv("DOCUMENT_INGESTION_SERVICE_URL", "").strip()
    if enabled and url:
        return DocumentIngestionClient(url, timeout_seconds=float(os.getenv("DOCUMENT_INGESTION_TIMEOUT_SECONDS", "20.0")))
    return InMemoryDocumentIngestionClient()


async def doc_ingest_file(filename: str, content_base64: str, content_type: str = "application/pdf", doc_type_hint: str | None = None, ocr_langs: str = "heb+eng", raw_text_override: str | None = None, source: str = "mcp", tenant_id: str = "default", *, client: DocumentClientProtocol | None = None) -> dict[str, Any]:
    """Ingest a PDF/PNG/JPG/WEBP document (<=15MB) with OCR, PII redaction, and structured extraction."""
    req = DocumentUploadRequest(filename=filename, content_type=content_type, content_base64=content_base64, tenant_id=tenant_id, doc_type_hint=doc_type_hint, source=source, ocr_langs=ocr_langs, raw_text_override=raw_text_override)
    return await (client or get_document_ingestion_client()).ingest(req)

async def doc_query_structured(doc_type: str | None = None, vendor: str | None = None, search_text: str | None = None, min_total: float | None = None, max_total: float | None = None, limit: int = 50, tenant_id: str = "default", *, client: DocumentClientProtocol | None = None) -> dict[str, Any]:
    """Read-Only tool: query tenant-scoped structured documents from document_ingestion_service."""
    req = DocumentQueryRequest(tenant_id=tenant_id, doc_type=doc_type, vendor=vendor, search_text=search_text, min_total=min_total, max_total=max_total, limit=max(1, min(int(limit), 200)))
    return await (client or get_document_ingestion_client()).query(req)

async def doc_get_receipt_summary(vendor: str | None = None, min_total: float | None = None, max_total: float | None = None, limit: int = 50, tenant_id: str = "default", *, client: DocumentClientProtocol | None = None) -> dict[str, Any]:
    """Read-Only tool: summarize tenant-scoped receipt/invoice spend, VAT, and vendor totals."""
    req = DocumentQueryRequest(tenant_id=tenant_id, doc_type=None, vendor=vendor, min_total=min_total, max_total=max_total, limit=max(1, min(int(limit), 200)))
    return await (client or get_document_ingestion_client()).receipt_summary(req)
