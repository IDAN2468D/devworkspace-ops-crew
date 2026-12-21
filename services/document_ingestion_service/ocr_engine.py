"""Upload validation, Pre-LLM PII redaction, and HE/EN OCR adapter (Phase 20)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Protocol

from services.document_ingestion_service.config import (
    ALLOWED_EXTENSIONS,
    ALLOWED_MIME_TYPES,
    MAX_FILE_BYTES,
)
from shared.schemas_phase20 import DocumentType, OCRPageResult

PII_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("API_KEY", re.compile(r"\b(AIza[0-9A-Za-z\-_]{20,}|sk-[0-9A-Za-z]{20,}|ghp_[0-9A-Za-z]{20,})\b")),
    ("BEARER_TOKEN", re.compile(r"Bearer\s+[A-Za-z0-9\-._~+/]+=*", re.I)),
    ("CREDIT_CARD", re.compile(r"\b(?:\d[ -]*?){13,16}\b")),
    ("IL_PHONE", re.compile(r"\b05\d[-]?\d{7}\b")),
    ("IL_ID", re.compile(r"(?:ת\.?ז\.?|ID)\s*[:#-]?\s*\d{8,9}\b", re.I)),
    ("SSN_OR_ID", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
)


class PayloadTooLargeError(ValueError):
    """Raised when uploaded file exceeds MAX_FILE_BYTES (mapped to HTTP 413)."""


class UnsupportedMediaError(ValueError):
    """Raised when file extension or MIME type is outside the strict allowlist (HTTP 415)."""


def redact_pii(text: str) -> tuple[str, list[str]]:
    """Deterministically mask secrets, cards, Israeli phones/IDs, SSNs, and emails."""
    masked, entities = text or "", []
    for label, pattern in PII_PATTERNS:
        if pattern.search(masked):
            masked = pattern.sub(f"[REDACTED_{label}]", masked)
            entities.append(label)
    return masked, entities


def wrap_untrusted_data(content: str, source: str = "document_ocr") -> str:
    """Wrap extracted OCR text in escaped <untrusted_data> delimiters."""
    safe_source = re.sub(r"[^a-zA-Z0-9_.:-]", "_", (source or "document_ocr").strip()) or "document_ocr"
    escaped = re.sub(r"</\s*untrusted_data\s*>", "&lt;/untrusted_data&gt;", content or "", flags=re.I)
    return f'<untrusted_data source="{safe_source}">\n{escaped}\n</untrusted_data>'


def validate_upload(
    filename: str,
    content_type: str,
    raw_bytes: bytes,
    *,
    max_bytes: int = MAX_FILE_BYTES,
) -> tuple[str, str]:
    """Validate byte size, extension allowlist, and matching MIME type."""
    if not raw_bytes:
        raise ValueError("Uploaded document is empty.")
    effective_max = min(max(1, int(max_bytes)), MAX_FILE_BYTES)
    if len(raw_bytes) > effective_max:
        raise PayloadTooLargeError(f"File size {len(raw_bytes)} exceeds limit {effective_max} bytes.")
    suffix = Path(filename or "").suffix.lower().lstrip(".")
    if suffix not in ALLOWED_EXTENSIONS:
        raise UnsupportedMediaError(f"Unsupported file extension '.{suffix}'; allowed: {sorted(ALLOWED_EXTENSIONS)}.")
    mime = (content_type or "").split(";", 1)[0].strip().lower()
    mapped = ALLOWED_MIME_TYPES.get(mime)
    if mapped is None:
        raise UnsupportedMediaError(f"Unsupported MIME type '{mime}'; allowed: {sorted(ALLOWED_MIME_TYPES)}.")
    if mapped != suffix:
        raise UnsupportedMediaError(f"MIME type '{mime}' does not match extension '.{suffix}'.")
    return suffix, mime


class OCREngineProtocol(Protocol):
    """Protocol implemented by deterministic mock and live Vision/OCR adapters."""

    def extract_pages(
        self,
        raw_bytes: bytes,
        *,
        filename: str,
        extension: str,
        languages: str = "heb+eng",
        doc_type_hint: DocumentType | None = None,
        raw_text_override: str | None = None,
    ) -> list[OCRPageResult]: ...


def _default_mock_text(filename: str, doc_type_hint: DocumentType | None) -> str:
    lower = f"{filename} {doc_type_hint or ''}".lower()
    if any(k in lower for k in ("contract", "agreement", "חוזה", "הסכם")):
        return (
            "הסכם שירותי ענן\n"
            "בין: חברת אלפא טק בע\"מ לבין: בטא מערכות בע\"מ\n"
            "Effective Date: 2026-12-21\n"
            "1. סעיף 1: אספקת שירותי אחסון וניטור 24/7.\n"
            "2. סעיף 2: שמירת סודיות ואבטחת מידע מלאה.\n"
            "| item | price |\n| cloud | 1200 |\n"
        )
    return (
        "ספק: סופרמרקט רמי לוי\n"
        "תאריך: 2026-12-21\n"
        "חלב טרי 2 x 7.50 = 15.00\n"
        "לחם מלא 1 x 12.00 = 12.00\n"
        "מע\"מ: 18.00\n"
        "סה\"כ: 118.00 ₪\n"
    )


class DeterministicMockOCREngine:
    """Offline CI-safe HE/EN OCR engine with Pre-LLM PII redaction and untrusted wrapping."""

    def extract_pages(
        self,
        raw_bytes: bytes,
        *,
        filename: str,
        extension: str,
        languages: str = "heb+eng",
        doc_type_hint: DocumentType | None = None,
        raw_text_override: str | None = None,
    ) -> list[OCRPageResult]:
        if raw_text_override is not None and raw_text_override.strip():
            text = raw_text_override
        else:
            is_binary_sig = raw_bytes.startswith((b"%PDF", b"\x89PNG", b"\xff\xd8\xff", b"RIFF"))
            decoded = ""
            if not is_binary_sig:
                try:
                    candidate = raw_bytes.decode("utf-8")
                    if candidate.strip() and all(ord(ch) >= 9 for ch in candidate[:200]):
                        decoded = candidate
                except UnicodeDecodeError:
                    decoded = ""
            text = decoded or _default_mock_text(filename, doc_type_hint)
        redacted, entities = redact_pii(text.strip())
        wrapped = wrap_untrusted_data(redacted, source=f"document_ocr_{extension}")
        return [
            OCRPageResult(
                page_number=1,
                language=languages or "heb+eng",
                raw_text=redacted,
                untrusted_text=wrapped,
                confidence=0.96,
                masked_entities=entities,
            )
        ]
