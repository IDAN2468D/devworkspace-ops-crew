from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import (
    JSON,
    DateTime,
    Engine,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    inspect,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from services.hitl_service.config import get_hitl_settings

settings = get_hitl_settings()

_V2_MIGRATION_COLUMNS: tuple[tuple[str, str], ...] = (
    ("tenant_id", "VARCHAR(64) NOT NULL DEFAULT 'default'"),
    ("risk_level", "VARCHAR(16) NOT NULL DEFAULT 'MEDIUM'"),
    ("idempotency_key", "VARCHAR(128)"),
    ("decision_idempotency_key", "VARCHAR(128)"),
    ("dry_run_preview", "JSON"),
    ("ttl_seconds", "INTEGER"),
    ("expires_at", "TIMESTAMP"),
    ("undone_at", "TIMESTAMP"),
)


def _prepare_sqlite_dir(db_url: str) -> None:
    if db_url.startswith("sqlite:///"):
        raw_path = db_url.replace("sqlite:///", "", 1)
        if raw_path and raw_path != ":memory:":
            Path(raw_path).parent.mkdir(parents=True, exist_ok=True)


_prepare_sqlite_dir(settings.database_url)
connect_args = {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}
engine = create_engine(settings.database_url, echo=False, future=True, connect_args=connect_args)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


class HITLBase(DeclarativeBase):
    pass


class PendingActionModel(HITLBase):
    __tablename__ = "pending_actions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "idempotency_key", name="uq_pending_actions_tenant_idempotency"),
    )

    action_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, default="default", index=True)
    agent_name: Mapped[str] = mapped_column(String(80), nullable=False)
    action_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    risk_level: Mapped[str] = mapped_column(String(16), nullable=False, default="MEDIUM", index=True)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    dry_run_preview: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending", index=True)
    decision_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    execution_result: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    decision_idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    ttl_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    undone_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )


def _ensure_v2_columns(active_engine: Engine) -> None:
    inspector = inspect(active_engine)
    if "pending_actions" not in inspector.get_table_names():
        return
    existing = {col["name"] for col in inspector.get_columns("pending_actions")}
    missing = [(name, ddl) for name, ddl in _V2_MIGRATION_COLUMNS if name not in existing]
    if not missing:
        return
    with active_engine.begin() as conn:
        for col_name, col_ddl in missing:
            conn.execute(text(f"ALTER TABLE pending_actions ADD COLUMN {col_name} {col_ddl}"))


def init_hitl_db(target_engine: Engine | None = None) -> None:
    active_engine = target_engine or engine
    HITLBase.metadata.create_all(bind=active_engine)
    _ensure_v2_columns(active_engine)


def get_hitl_session() -> Session:
    return SessionLocal()
