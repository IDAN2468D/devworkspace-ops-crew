"""Parameterized SQLAlchemy Core helpers for PostgreSQL consolidated_memories."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text

from shared.schemas_phase21 import MemoryCategory, MemoryFact

_SELECT_COLS = (
    "id, tenant_id, category, subject_key, fact_text, confidence, "
    "decay_score, superseded_by, source_ref, created_at, updated_at"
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


def _row_to_fact(row: Any) -> MemoryFact:
    m = row._mapping if hasattr(row, "_mapping") else row
    return MemoryFact(
        id=str(m["id"]),
        tenant_id=str(m["tenant_id"]),
        category=str(m["category"]),  # type: ignore[arg-type]
        subject_key=str(m["subject_key"]),
        fact_text=str(m["fact_text"]),
        confidence=float(m["confidence"]),
        decay_score=float(m["decay_score"]),
        superseded_by=str(m["superseded_by"]) if m["superseded_by"] is not None else None,
        source_ref=str(m["source_ref"] or "agent_run"),
        created_at=_parse_dt(m["created_at"]),
        updated_at=_parse_dt(m["updated_at"]),
    )


def upsert_memory_row(engine: Any, fact: MemoryFact) -> None:
    """Insert or update a MemoryFact row idempotently."""
    stmt = text(
        "INSERT INTO consolidated_memories (id, tenant_id, category, subject_key, fact_text, "
        "confidence, decay_score, superseded_by, source_ref, created_at, updated_at) "
        "VALUES (:id, :tenant_id, :category, :subject_key, :fact_text, :confidence, :decay_score, "
        ":superseded_by, :source_ref, :created_at, :updated_at) "
        "ON CONFLICT (id) DO UPDATE SET fact_text = EXCLUDED.fact_text, "
        "confidence = EXCLUDED.confidence, decay_score = EXCLUDED.decay_score, "
        "superseded_by = EXCLUDED.superseded_by, source_ref = EXCLUDED.source_ref, "
        "updated_at = EXCLUDED.updated_at"
    )
    with engine.begin() as conn:
        conn.execute(stmt, {
            "id": fact.id,
            "tenant_id": fact.tenant_id,
            "category": fact.category,
            "subject_key": fact.subject_key,
            "fact_text": fact.fact_text,
            "confidence": fact.confidence,
            "decay_score": fact.decay_score,
            "superseded_by": fact.superseded_by,
            "source_ref": fact.source_ref,
            "created_at": _db_ts(engine, fact.created_at),
            "updated_at": _db_ts(engine, fact.updated_at),
        })


def mark_superseded_db(
    engine: Any, *, tenant_id: str, old_fact_id: str, winner_fact_id: str, updated_at: datetime,
) -> None:
    """Mark an older tenant-scoped memory fact as superseded by a newer fact."""
    stmt = text(
        "UPDATE consolidated_memories SET superseded_by = :winner_id, updated_at = :updated_at "
        "WHERE id = :old_id AND tenant_id = :tenant_id"
    )
    with engine.begin() as conn:
        conn.execute(stmt, {
            "winner_id": winner_fact_id,
            "updated_at": _db_ts(engine, updated_at),
            "old_id": old_fact_id,
            "tenant_id": tenant_id,
        })


def fetch_active_for_key(
    engine: Any, tenant_id: str, category: str, subject_key: str,
) -> list[MemoryFact]:
    """Fetch active tenant-scoped facts sharing (category, subject_key) for conflict checks."""
    stmt = text(
        f"SELECT {_SELECT_COLS} FROM consolidated_memories "
        "WHERE tenant_id = :tenant_id AND category = :category "
        "AND subject_key = :subject_key AND superseded_by IS NULL LIMIT 50"
    )
    with engine.connect() as conn:
        rows = conn.execute(
            stmt, {"tenant_id": tenant_id, "category": category, "subject_key": subject_key},
        ).fetchall()
    return [_row_to_fact(r) for r in rows]


def fetch_memory_by_id(engine: Any, fact_id: str, tenant_id: str) -> MemoryFact | None:
    """Fetch a single tenant-scoped memory fact by ID."""
    stmt = text(
        f"SELECT {_SELECT_COLS} FROM consolidated_memories "
        "WHERE id = :id AND tenant_id = :tenant_id LIMIT 1"
    )
    with engine.connect() as conn:
        row = conn.execute(stmt, {"id": fact_id, "tenant_id": tenant_id}).fetchone()
    return _row_to_fact(row) if row is not None else None


def list_memories_db(
    engine: Any, tenant_id: str, *, category: MemoryCategory | None = None,
    include_superseded: bool = False, limit: int = 50,
) -> list[MemoryFact]:
    """List tenant-scoped memory facts ordered by updated_at descending."""
    clauses = ["tenant_id = :tenant_id"]
    params: dict[str, Any] = {"tenant_id": tenant_id, "limit": max(1, min(int(limit), 500))}
    if category is not None:
        clauses.append("category = :category")
        params["category"] = category
    if not include_superseded:
        clauses.append("superseded_by IS NULL")
    stmt = text(
        f"SELECT {_SELECT_COLS} FROM consolidated_memories "
        f"WHERE {' AND '.join(clauses)} ORDER BY updated_at DESC LIMIT :limit"
    )
    with engine.connect() as conn:
        rows = conn.execute(stmt, params).fetchall()
    return [_row_to_fact(r) for r in rows]


def delete_memory_db(engine: Any, fact_id: str, tenant_id: str) -> bool:
    """Delete a tenant-scoped memory fact and return True if a row was removed."""
    stmt = text(
        "DELETE FROM consolidated_memories WHERE id = :id AND tenant_id = :tenant_id"
    )
    with engine.begin() as conn:
        res = conn.execute(stmt, {"id": fact_id, "tenant_id": tenant_id})
    return bool(res.rowcount and res.rowcount > 0)
