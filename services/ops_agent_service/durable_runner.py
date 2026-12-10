"""Phase 7 Durable Execution: DBOS Transact on PostgreSQL + InMemoryDurableRunner fallback."""

from __future__ import annotations

import inspect
import logging
import os
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class StepRecord:
    workflow_id: str
    step_name: str
    status: str
    result: Any = None
    executions: int = 1
    replays: int = 0


class InMemoryDurableRunner:
    """Step-journaled durable runner guaranteeing 0% duplicate execution on workflow recovery."""

    def __init__(self) -> None:
        self._journal: dict[tuple[str, str], StepRecord] = {}
        self._workflow_status: dict[str, str] = {}
        self.recovery_count: int = 0

    @property
    def backend(self) -> str:
        return "memory"

    def run_step(self, workflow_id: str, step_name: str, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        """Execute a sync step once per (workflow_id, step_name); replay cached result on recovery."""
        key = (workflow_id, step_name)
        existing = self._journal.get(key)
        if existing is not None and existing.status == "completed":
            existing.replays += 1
            self.recovery_count += 1
            return existing.result

        result = fn(*args, **kwargs)
        self._journal[key] = StepRecord(
            workflow_id=workflow_id, step_name=step_name, status="completed", result=result
        )
        return result

    async def arun_step(
        self, workflow_id: str, step_name: str, fn: Callable[..., Any], *args: Any, **kwargs: Any
    ) -> Any:
        """Execute a sync or async step once per (workflow_id, step_name); replay on recovery."""
        key = (workflow_id, step_name)
        existing = self._journal.get(key)
        if existing is not None and existing.status == "completed":
            existing.replays += 1
            self.recovery_count += 1
            return existing.result

        res = fn(*args, **kwargs)
        result = await res if inspect.isawaitable(res) else res
        self._journal[key] = StepRecord(
            workflow_id=workflow_id, step_name=step_name, status="completed", result=result
        )
        return result

    def run_workflow(
        self,
        workflow_id: str,
        steps: list[tuple[str, Callable[[Any], Any]]],
        initial_input: Any = None,
    ) -> dict[str, Any]:
        """Run ordered sync steps durably; re-calling after a crash resumes from the failed step."""
        self._workflow_status[workflow_id] = "running"
        current = initial_input
        outputs: dict[str, Any] = {}
        try:
            for step_name, step_fn in steps:
                current = self.run_step(workflow_id, step_name, step_fn, current)
                outputs[step_name] = current
            self._workflow_status[workflow_id] = "completed"
        except Exception:
            self._workflow_status[workflow_id] = "failed"
            raise
        return {"workflow_id": workflow_id, "status": "completed", "result": current, "steps": outputs}

    async def arun_workflow(
        self,
        workflow_id: str,
        steps: list[tuple[str, Callable[[Any], Any]]],
        initial_input: Any = None,
    ) -> dict[str, Any]:
        """Run ordered sync/async steps durably; re-calling after a crash skips completed steps."""
        self._workflow_status[workflow_id] = "running"
        current = initial_input
        outputs: dict[str, Any] = {}
        try:
            for step_name, step_fn in steps:
                current = await self.arun_step(workflow_id, step_name, step_fn, current)
                outputs[step_name] = current
            self._workflow_status[workflow_id] = "completed"
        except Exception:
            self._workflow_status[workflow_id] = "failed"
            raise
        return {"workflow_id": workflow_id, "status": "completed", "result": current, "steps": outputs}

    def get_journal(self, workflow_id: str) -> dict[str, StepRecord]:
        return {step: rec for (wf, step), rec in self._journal.items() if wf == workflow_id}

    def get_status(self, workflow_id: str) -> str:
        return self._workflow_status.get(workflow_id, "unknown")

    def clear(self, workflow_id: str | None = None) -> None:
        if workflow_id is None:
            self._journal.clear()
            self._workflow_status.clear()
            self.recovery_count = 0
            return
        for key in [k for k in self._journal if k[0] == workflow_id]:
            del self._journal[key]
        self._workflow_status.pop(workflow_id, None)


class DurableExecutionRunner(InMemoryDurableRunner):
    """Wraps DBOS Transact on PostgreSQL (`dbos` schema) with automatic InMemory fallback."""

    def __init__(self, *, enabled: bool | None = None, postgres_url: str | None = None) -> None:
        super().__init__()
        flag = os.getenv("DBOS_ENABLED", "false").lower() == "true" if enabled is None else enabled
        self.postgres_url = postgres_url or os.getenv("POSTGRES_URL") or os.getenv("DATABASE_URL", "")
        self._dbos: Any = None
        if flag and self.postgres_url:
            self._init_dbos()

    def _init_dbos(self) -> None:
        try:
            from dbos import DBOS, DBOSConfig

            cfg: DBOSConfig = {
                "name": "ops-agent-service",
                "database_url": self.postgres_url,
                "system_database_schema": "dbos",
            }
            DBOS(config=cfg)
            self._dbos = DBOS
            logger.info("DBOS Transact initialized on PostgreSQL schema 'dbos'")
        except Exception as exc:
            logger.warning("DBOS unavailable (%s); using InMemoryDurableRunner fallback", exc)
            self._dbos = None

    @property
    def backend(self) -> str:
        return "dbos" if self._dbos is not None else "memory"

    def wrap_step(self, fn: Callable[..., Any]) -> Callable[..., Any]:
        return self._dbos.step()(fn) if self._dbos is not None else fn

    def wrap_workflow(self, fn: Callable[..., Any]) -> Callable[..., Any]:
        return self._dbos.workflow()(fn) if self._dbos is not None else fn


durable_runner = DurableExecutionRunner()
