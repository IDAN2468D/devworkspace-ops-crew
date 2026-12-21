"""Memory storage (PostgreSQL + ChromaDB sync + InMemory fallback) & Kafka events."""

from __future__ import annotations

import logging
import re
from datetime import UTC, datetime
from typing import Any

from services.memory_consolidation_service.chroma_sync import ChromaSyncAdapter
from services.memory_consolidation_service.conflict_resolver import (
    compute_decay_score,
    resolve_conflicts,
)
from services.memory_consolidation_service.extractor import extract_facts_from_batch
from services.memory_consolidation_service.pg_queries import (
    delete_memory_db,
    fetch_active_for_key,
    fetch_memory_by_id,
    list_memories_db,
    mark_superseded_db,
    upsert_memory_row,
)
from shared.events import KafkaEventBus
from shared.events_topics import (
    TOPIC_MEMORY_CONFLICT_RESOLVED,
    TOPIC_MEMORY_CONSOLIDATED,
    TOPIC_MEMORY_PURGED,
)
from shared.schemas_phase21 import (
    MemoryCategory,
    MemoryConflictResolution,
    MemoryConsolidationBatch,
    MemoryFact,
    MemoryForgetRequest,
    MemoryQueryRequest,
)

logger = logging.getLogger(__name__)
_TOKEN_RE = re.compile(r"[\w\u0590-\u05ff]+", re.U)
__all__ = ["ChromaSyncAdapter", "InMemoryMemoryStore", "MemoryConsolidationService", "PostgresMemoryStore"]


class InMemoryMemoryStore:
    """Tenant-isolated consolidated memory store with decay scoring and conflict resolution."""

    def __init__(self, *, half_life_days: float = 30.0, chroma_sync: ChromaSyncAdapter | None = None) -> None:
        self._facts: dict[str, MemoryFact] = {}
        self.half_life_days = half_life_days
        self.chroma_sync = chroma_sync or ChromaSyncAdapter(enabled=False)

    @property
    def backend(self) -> str:
        return "in_memory"

    def upsert_fact(self, fact: MemoryFact, *, now: datetime | None = None) -> tuple[MemoryFact, list[MemoryConflictResolution]]:
        fact.decay_score = compute_decay_score(fact.created_at, half_life_days=self.half_life_days, now=now)
        resolved, resolutions = resolve_conflicts(fact, list(self._facts.values()))
        self._facts[resolved.id] = resolved
        if resolved.superseded_by is None:
            self.chroma_sync.upsert(resolved)
        for res in resolutions:
            old = self._facts.get(res.superseded_fact_id)
            if old is not None and old.superseded_by is not None:
                self.chroma_sync.delete(old.id)
        return resolved, resolutions

    def get(self, fact_id: str, tenant_id: str) -> MemoryFact | None:
        fact = self._facts.get(fact_id)
        return fact if (fact is not None and fact.tenant_id == tenant_id) else None

    def list_facts(
        self, tenant_id: str, *, category: MemoryCategory | None = None,
        include_superseded: bool = False, limit: int = 50,
    ) -> list[MemoryFact]:
        items = [f for f in self._facts.values() if f.tenant_id == tenant_id and (category is None or f.category == category) and (include_superseded or f.superseded_by is None)]
        for f in items:
            f.decay_score = compute_decay_score(f.created_at, half_life_days=self.half_life_days)
        items.sort(key=lambda f: f.updated_at, reverse=True)
        return items[: max(1, limit)]

    def search(self, req: MemoryQueryRequest) -> list[MemoryFact]:
        q_tokens = {t.lower() for t in _TOKEN_RE.findall(req.query)}
        candidates = self.list_facts(req.tenant_id, category=req.category, include_superseded=req.include_superseded, limit=500)
        scored: list[tuple[float, MemoryFact]] = []
        for fact in candidates:
            if fact.decay_score < req.min_decay_score:
                continue
            f_tokens = {t.lower() for t in _TOKEN_RE.findall(f"{fact.subject_key} {fact.fact_text}")}
            overlap = (len(q_tokens & f_tokens) / max(1, len(q_tokens))) if q_tokens else 1.0
            if q_tokens and overlap == 0.0:
                continue
            scored.append((overlap * fact.confidence * fact.decay_score, fact))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [fact for _, fact in scored[: req.limit]]

    def delete(self, fact_id: str, tenant_id: str) -> MemoryFact | None:
        fact = self.get(fact_id, tenant_id)
        if fact is None:
            return None
        self._facts.pop(fact_id, None)
        self.chroma_sync.delete(fact_id)
        return fact


class PostgresMemoryStore(InMemoryMemoryStore):
    """PostgreSQL consolidated_memories adapter with automatic InMemory fallback."""

    def __init__(self, database_url: str, *, enabled: bool = False, half_life_days: float = 30.0, chroma_sync: ChromaSyncAdapter | None = None) -> None:
        super().__init__(half_life_days=half_life_days, chroma_sync=chroma_sync)
        self.database_url, self.enabled, self._engine = database_url, enabled, None
        if enabled and database_url:
            try:
                from sqlalchemy import create_engine

                self._engine = create_engine(database_url, pool_pre_ping=True)
            except Exception as exc:
                logger.warning("Postgres memory store unavailable (%s); falling back to memory", exc)

    @property
    def backend(self) -> str:
        return "postgres" if self._engine is not None else "in_memory"

    def _pg(self, op: str, fn: Any, fallback: Any) -> Any:
        if self._engine is not None:
            try:
                return fn()
            except Exception as exc:
                logger.warning("Postgres memory %s failed (%s); falling back to memory", op, exc)
        return fallback()

    def _cache(self, fact: MemoryFact) -> MemoryFact:
        self._facts[fact.id] = fact
        return fact

    def upsert_fact(self, fact: MemoryFact, *, now: datetime | None = None) -> tuple[MemoryFact, list[MemoryConflictResolution]]:
        if self._engine is not None:
            for existing in self._pg("conflict fetch", lambda: fetch_active_for_key(self._engine, fact.tenant_id, fact.category, fact.subject_key), list):
                self._cache(existing)
        saved, resolutions = super().upsert_fact(fact, now=now)
        def _write() -> None:
            upsert_memory_row(self._engine, saved)
            for res in resolutions:
                mark_superseded_db(self._engine, tenant_id=res.tenant_id, old_fact_id=res.superseded_fact_id, winner_fact_id=res.winner_fact_id, updated_at=res.resolved_at)
        self._pg("upsert", _write, lambda: None)
        return saved, resolutions

    def get(self, fact_id: str, tenant_id: str) -> MemoryFact | None:
        base = super().get
        return self._pg("get", lambda: self._cache(r) if (r := fetch_memory_by_id(self._engine, fact_id, tenant_id)) else base(fact_id, tenant_id), lambda: base(fact_id, tenant_id))

    def list_facts(self, tenant_id: str, *, category: MemoryCategory | None = None, include_superseded: bool = False, limit: int = 50) -> list[MemoryFact]:
        base = super().list_facts
        def _read() -> list[MemoryFact]:
            rows = [self._cache(r) for r in list_memories_db(self._engine, tenant_id, category=category, include_superseded=include_superseded, limit=limit)]
            for f in rows:
                f.decay_score = compute_decay_score(f.created_at, half_life_days=self.half_life_days)
            return rows
        return self._pg("list", _read, lambda: base(tenant_id, category=category, include_superseded=include_superseded, limit=limit))

    def delete(self, fact_id: str, tenant_id: str) -> MemoryFact | None:
        target = self.get(fact_id, tenant_id)
        if target is None:
            return None
        self._pg("delete", lambda: delete_memory_db(self._engine, fact_id, tenant_id), lambda: False)
        self._facts.pop(fact_id, None)
        self.chroma_sync.delete(fact_id)
        return target


class MemoryConsolidationService:
    """Orchestrates distillation, conflict resolution, persistence, and Kafka events."""

    def __init__(self, store: InMemoryMemoryStore, event_bus: KafkaEventBus, *, min_confidence: float = 0.65) -> None:
        self.store, self.event_bus, self.min_confidence = store, event_bus, min_confidence

    async def consolidate_batch(self, batch: MemoryConsolidationBatch) -> dict[str, Any]:
        threshold = max(self.min_confidence, batch.min_confidence)
        facts, rejected = extract_facts_from_batch(batch, min_confidence=threshold)
        stored, resolutions = [], []
        for fact in facts:
            saved, res_list = self.store.upsert_fact(fact)
            stored.append(saved)
            resolutions.extend(res_list)
            for res in res_list:
                await self.event_bus.publish(topic=TOPIC_MEMORY_CONFLICT_RESOLVED, event_type=TOPIC_MEMORY_CONFLICT_RESOLVED, payload=res.model_dump(mode="json"), key=f"{res.tenant_id}:{res.subject_key}")
        if stored:
            await self.event_bus.publish(topic=TOPIC_MEMORY_CONSOLIDATED, event_type=TOPIC_MEMORY_CONSOLIDATED, payload={"batch_id": batch.batch_id, "tenant_id": batch.tenant_id, "count": len(stored), "fact_ids": [f.id for f in stored]}, key=batch.tenant_id)
        return {"batch_id": batch.batch_id, "tenant_id": batch.tenant_id, "stored_count": len(stored), "rejected_count": len(rejected), "conflicts_resolved": len(resolutions), "facts": [f.model_dump(mode="json") for f in stored], "rejected": rejected, "resolutions": [r.model_dump(mode="json") for r in resolutions]}

    async def forget_fact(self, fact_id: str, req: MemoryForgetRequest) -> dict[str, Any] | None:
        removed = self.store.delete(fact_id, req.tenant_id)
        if removed is None:
            return None
        now = datetime.now(UTC)
        payload = {"fact_id": fact_id, "tenant_id": req.tenant_id, "category": removed.category, "subject_key": removed.subject_key, "reason": req.reason, "requested_by": req.requested_by, "hitl_approval_id": req.hitl_approval_id, "purged_at": now.isoformat()}
        await self.event_bus.publish(topic=TOPIC_MEMORY_PURGED, event_type=TOPIC_MEMORY_PURGED, payload=payload, key=req.tenant_id)
        return {"status": "purged", **payload}
