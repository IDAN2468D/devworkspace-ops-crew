"""Parameterized SQLAlchemy Core helpers for PostgreSQL ingested_documents."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text

from shared.schemas_phase20 import DocumentIngestionRecord, DocumentQueryRequest

_ALLOWED_EXTENSIONS = ("pdf", "png", "jpg", "webp")
_SELECT_COLS = (
    "id, tenant_id, filename, content_type, doc_type, sha256, "
    "size_bytes, extracted_text, structured_json, source, created_at"
)


def _db_ts(engine: Any, value: datetime) -> Any:
    return value.isoformat() if getattr(getattr(engine, "dialect", None), "name", "") == "sqlite" else value


def _parse_dt(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    if isinstance(value, str) and value.strip():
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)
    return datetime.now(UTC)


def _row_to_record(row: Any, wrap_untrusted: Any) -> DocumentIngestionRecord:
    mapping = row._mapping if hasattr(row, "_mapping") else row
    filename = str(mapping["filename"] or "")
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else "pdf"
    if ext not in _ALLOWED_EXTENSIONS:
        ext = "pdf"
    raw_json = mapping["structured_json"]
    if isinstance(raw_json, str):
        try:
            structured = json.loads(raw_json) if raw_json else {}
        except json.JSONDecodeError:
            structured = {}
    elif isinstance(raw_json, dict):
        structured = raw_json
    else:
        structured = {}
    extracted = str(mapping["extracted_text"] or "")
    return DocumentIngestionRecord(
        doc_id=str(mapping["id"]),
        tenant_id=str(mapping["tenant_id"]),
        filename=filename,
        content_type=str(mapping["content_type"] or "application/pdf"),
        extension=ext,  # type: ignore[arg-type]
        doc_type=str(mapping["doc_type"] or "generic"),  # type: ignore[arg-type]
        sha256=str(mapping["sha256"]),
        size_bytes=int(mapping["size_bytes"] or 0),
        extracted_text=extracted,
        untrusted_text=wrap_untrusted(extracted, source="document_ocr"),
        structured_json=structured,
        source=str(mapping["source"] or "api"),
        created_at=_parse_dt(mapping["created_at"]),
    )


def insert_document_row(engine: Any, record: DocumentIngestionRecord) -> None:
    """Insert a DocumentIngestionRecord idempotently by (tenant_id, sha256)."""
    stmt = text(
        "INSERT INTO ingested_documents (id, tenant_id, filename, content_type, doc_type, "
        "sha256, size_bytes, extracted_text, structured_json, source, created_at) "
        "VALUES (:id, :tenant_id, :filename, :content_type, :doc_type, :sha256, :size_bytes, "
        ":extracted_text, :structured_json, :source, :created_at) "
        "ON CONFLICT (tenant_id, sha256) DO NOTHING"
    )
    with engine.begin() as conn:
        conn.execute(stmt, {
            "id": record.doc_id,
            "tenant_id": record.tenant_id,
            "filename": record.filename,
            "content_type": record.content_type,
            "doc_type": record.doc_type,
            "sha256": record.sha256,
            "size_bytes": record.size_bytes,
            "extracted_text": record.extracted_text,
            "structured_json": json.dumps(record.structured_json, ensure_ascii=False),
            "source": record.source,
            "created_at": _db_ts(engine, record.created_at),
        })


def fetch_document_by_sha256(
    engine: Any, tenant_id: str, sha256: str, wrap_untrusted: Any,
) -> DocumentIngestionRecord | None:
    """Fetch a single tenant-scoped document by SHA-256 hash."""
    stmt = text(
        f"SELECT {_SELECT_COLS} FROM ingested_documents "
        "WHERE tenant_id = :tenant_id AND sha256 = :sha256 LIMIT 1"
    )
    with engine.connect() as conn:
        row = conn.execute(stmt, {"tenant_id": tenant_id, "sha256": sha256}).fetchone()
    return _row_to_record(row, wrap_untrusted) if row is not None else None


def fetch_document_by_id(
    engine: Any, doc_id: str, tenant_id: str, wrap_untrusted: Any,
) -> DocumentIngestionRecord | None:
    """Fetch a single tenant-scoped document by doc_id."""
    stmt = text(
        f"SELECT {_SELECT_COLS} FROM ingested_documents "
        "WHERE id = :id AND tenant_id = :tenant_id LIMIT 1"
    )
    with engine.connect() as conn:
        row = conn.execute(stmt, {"id": doc_id, "tenant_id": tenant_id}).fetchone()
    return _row_to_record(row, wrap_untrusted) if row is not None else None


def query_documents_db(
    engine: Any, req: DocumentQueryRequest, wrap_untrusted: Any, matcher: Any,
) -> list[DocumentIngestionRecord]:
    """Query tenant-scoped documents using parameterized SQL plus JSON attribute filtering."""
    clauses = ["tenant_id = :tenant_id"]
    params: dict[str, Any] = {"tenant_id": req.tenant_id}
    if req.doc_type:
        clauses.append("doc_type = :doc_type")
        params["doc_type"] = req.doc_type
    if req.search_text:
        clauses.append(
            "(LOWER(filename) LIKE :needle OR LOWER(extracted_text) LIKE :needle "
            "OR LOWER(structured_json) LIKE :needle)"
        )
        params["needle"] = f"%{req.search_text.strip().lower()}%"
    needs_post_filter = bool(req.vendor or req.min_total is not None or req.max_total is not None)
    safe_limit = max(1, min(int(req.limit), 500))
    sql_limit = max(safe_limit * 5, 500) if needs_post_filter else safe_limit
    params["limit"] = sql_limit
    stmt = text(
        f"SELECT {_SELECT_COLS} FROM ingested_documents "
        f"WHERE {' AND '.join(clauses)} ORDER BY created_at DESC LIMIT :limit"
    )
    with engine.connect() as conn:
        rows = conn.execute(stmt, params).fetchall()
    records = [_row_to_record(r, wrap_untrusted) for r in rows]
    filtered = [r for r in records if matcher(r, req)]
    return filtered[:safe_limit]
