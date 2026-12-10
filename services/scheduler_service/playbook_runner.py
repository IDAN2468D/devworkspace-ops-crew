"""Phase 10.3 Persistent Playbook Store (Postgres + InMemory) & Durable DAG Runner."""

from __future__ import annotations

import inspect
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, String, create_engine, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

from services.ops_agent_service.playbook_compiler import (
    PlaybookDAG,
    PlaybookStep,
    validate_playbook_dag,
)

try:
    from services.ops_agent_service.durable_runner import InMemoryDurableRunner
except ImportError:  # pragma: no cover
    InMemoryDurableRunner = None  # type: ignore[assignment,misc]

PLAYBOOK_EXECUTED_TOPIC = "playbook.executed"


class PlaybookBase(DeclarativeBase):
    pass

class PlaybookModel(PlaybookBase):
    __tablename__ = "playbooks"
    playbook_id: Mapped[str] = mapped_column(String(120), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    dag_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    trigger_cron: Mapped[str | None] = mapped_column(String(120), nullable=True)
    trigger_topic: Mapped[str | None] = mapped_column(String(120), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))


class InMemoryPlaybookStore:
    """Tenant-isolated in-memory store for PlaybookDAG persistence."""

    def __init__(self) -> None:
        self._items: dict[tuple[str, str], PlaybookDAG] = {}
    def save(self, dag: PlaybookDAG) -> PlaybookDAG:
        validate_playbook_dag(dag)
        self._items[(dag.tenant_id, dag.playbook_id)] = dag.model_copy(deep=True)
        return dag
    def get(self, playbook_id: str, *, tenant_id: str) -> PlaybookDAG | None:
        item = self._items.get((tenant_id, playbook_id))
        return item.model_copy(deep=True) if item else None
    def list_for_tenant(self, tenant_id: str, *, enabled_only: bool = False) -> list[PlaybookDAG]:
        return [d.model_copy(deep=True) for (t, _), d in self._items.items() if t == tenant_id and (not enabled_only or d.enabled)]
    def delete(self, playbook_id: str, *, tenant_id: str) -> bool:
        return self._items.pop((tenant_id, playbook_id), None) is not None


class PostgresPlaybookStore:
    """SQLAlchemy-backed PlaybookStore (PostgreSQL or SQLite) with tenant isolation."""

    def __init__(self, database_url: str) -> None:
        cargs = {"check_same_thread": False} if database_url.startswith("sqlite") else {}
        self.engine: Engine = create_engine(database_url, echo=False, future=True, connect_args=cargs)
        PlaybookBase.metadata.create_all(bind=self.engine)
        self._sf = sessionmaker(bind=self.engine, autoflush=False, autocommit=False)

    def save(self, dag: PlaybookDAG) -> PlaybookDAG:
        validate_playbook_dag(dag)
        with self._sf() as s:
            row = s.get(PlaybookModel, dag.playbook_id)
            if row is not None and row.tenant_id != dag.tenant_id:
                raise PermissionError(f"Playbook '{dag.playbook_id}' belongs to another tenant")
            data = dag.model_dump(mode="json")
            if row is None:
                s.add(PlaybookModel(
                    playbook_id=dag.playbook_id, tenant_id=dag.tenant_id, name=dag.name, dag_json=data,
                    trigger_cron=dag.trigger_cron, trigger_topic=dag.trigger_topic, enabled=dag.enabled,
                ))
            else:
                row.name, row.dag_json, row.trigger_cron, row.trigger_topic, row.enabled = dag.name, data, dag.trigger_cron, dag.trigger_topic, dag.enabled
            s.commit()
        return dag

    def get(self, playbook_id: str, *, tenant_id: str) -> PlaybookDAG | None:
        with self._sf() as s:
            row = s.execute(
                select(PlaybookModel).where(PlaybookModel.playbook_id == playbook_id, PlaybookModel.tenant_id == tenant_id)
            ).scalar_one_or_none()
            return PlaybookDAG.model_validate(row.dag_json) if row else None

    def list_for_tenant(self, tenant_id: str, *, enabled_only: bool = False) -> list[PlaybookDAG]:
        with self._sf() as s:
            stmt = select(PlaybookModel).where(PlaybookModel.tenant_id == tenant_id)
            if enabled_only:
                stmt = stmt.where(PlaybookModel.enabled.is_(True))
            return [PlaybookDAG.model_validate(r.dag_json) for r in s.execute(stmt).scalars().all()]

    def delete(self, playbook_id: str, *, tenant_id: str) -> bool:
        with self._sf() as s:
            row = s.execute(
                select(PlaybookModel).where(PlaybookModel.playbook_id == playbook_id, PlaybookModel.tenant_id == tenant_id)
            ).scalar_one_or_none()
            if row is None:
                return False
            s.delete(row)
            s.commit()
            return True


class PlaybookRunner:
    """Executes PlaybookDAG steps durably, honoring requires_hitl and on_failure policies."""

    def __init__(
        self, store: InMemoryPlaybookStore | PostgresPlaybookStore | None = None, *,
        step_executor: Callable[[PlaybookStep, dict[str, Any]], Any] | None = None,
        hitl_enqueuer: Callable[[PlaybookDAG, PlaybookStep], Any] | None = None,
        event_publisher: Callable[[str, dict[str, Any]], Any] | None = None, max_retries: int = 2,
    ) -> None:
        self.store = store or InMemoryPlaybookStore()
        self._step_executor = step_executor or (lambda st, _ctx: {"agent": st.agent_name, "ok": True, "instruction": st.instruction})
        self._hitl_enqueuer = hitl_enqueuer
        self._event_publisher = event_publisher
        self.max_retries = max(1, max_retries)
        self._durable = InMemoryDurableRunner() if InMemoryDurableRunner is not None else None

    async def _invoke(self, fn: Callable[..., Any], *args: Any) -> Any:
        res = fn(*args)
        return await res if inspect.isawaitable(res) else res

    async def run(
        self, dag: PlaybookDAG, *, run_id: str | None = None, approved_steps: set[str] | None = None, context: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        validate_playbook_dag(dag)
        rid, approved = run_id or f"pbrun_{uuid.uuid4().hex[:12]}", approved_steps or set()
        ctx: dict[str, Any] = {"run_id": rid, "playbook_id": dag.playbook_id, "tenant_id": dag.tenant_id, **(context or {})}
        results, status, hitl_pending, failed = [], "completed", None, 0
        for step in dag.steps:
            if step.requires_hitl and step.step_id not in approved:
                hres = await self._invoke(self._hitl_enqueuer, dag, step) if self._hitl_enqueuer else {"queued": True}
                results.append({"step_id": step.step_id, "status": "awaiting_hitl", "hitl": hres})
                status, hitl_pending = "awaiting_hitl", step.step_id
                break
            err, out = None, None
            for _ in range((self.max_retries + 1) if step.on_failure == "retry" else 1):
                try:
                    out = (await self._durable.arun_step(rid, step.step_id, self._step_executor, step, ctx)
                           if self._durable is not None else await self._invoke(self._step_executor, step, ctx))
                    err = None
                    break
                except Exception as exc:
                    err = str(exc)
            if err is None:
                results.append({"step_id": step.step_id, "status": "completed", "output": out})
                ctx[f"step:{step.step_id}"] = out
            else:
                failed += 1
                results.append({"step_id": step.step_id, "status": "failed", "error": err, "policy": step.on_failure})
                if step.on_failure == "abort":
                    status = "aborted"
                    break
                status = "completed_with_warnings" if step.on_failure == "notify" else "failed"
        event = {
            "topic": PLAYBOOK_EXECUTED_TOPIC, "run_id": rid, "playbook_id": dag.playbook_id, "tenant_id": dag.tenant_id,
            "status": status, "steps_executed": len(results), "steps_failed": failed,
            "hitl_pending_step": hitl_pending, "executed_at": datetime.now(UTC).isoformat(),
        }
        if self._event_publisher is not None:
            await self._invoke(self._event_publisher, PLAYBOOK_EXECUTED_TOPIC, event)
        return {**event, "step_results": results, "event": event}
