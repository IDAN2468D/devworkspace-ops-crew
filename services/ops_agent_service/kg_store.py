"""Phase 10.2 Persistent Bi-Temporal Knowledge Graph Store + Multi-Hop BFS Blast Radius."""

from __future__ import annotations

import json
import logging
import os
from collections import deque
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field

from shared.schemas_phase7 import BiTemporalEdge, GraphNeighborsResponse

logger = logging.getLogger(__name__)
TraversalDirection = Literal["outgoing", "incoming", "both"]

KG_EDGES_DDL = (
    "CREATE TABLE IF NOT EXISTS kg_edges (id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, "
    "source_entity TEXT NOT NULL, relation TEXT NOT NULL, target_entity TEXT NOT NULL, "
    "valid_from TIMESTAMPTZ NOT NULL, valid_to TIMESTAMPTZ NULL, metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb)",
    "CREATE INDEX IF NOT EXISTS idx_kg_edges_tenant_src_valid ON kg_edges (tenant_id, source_entity, valid_to)",
)


def _to_utc(dt: datetime | None) -> datetime:
    return datetime.now(UTC) if dt is None else (dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC))


def _norm_tenant(tenant_id: str | None) -> str:
    return (tenant_id or "").strip().lower() or "default"


class BlastRadiusResult(BaseModel):
    root_entity: str
    tenant_id: str
    max_depth: int
    depths: dict[str, int] = Field(default_factory=dict)
    affected_entities: list[str] = Field(default_factory=list)
    traversed_edges: list[BiTemporalEdge] = Field(default_factory=list)
    total_impacted: int = 0


def bfs_blast_radius(
    edges: list[BiTemporalEdge], *, tenant_id: str, root_entity: str, max_depth: int = 3, direction: TraversalDirection = "outgoing"
) -> BlastRadiusResult:
    """Multi-hop BFS over active tenant edges with cycle protection up to `max_depth`."""
    limit = max(0, int(max_depth))
    adj: dict[str, list[tuple[str, BiTemporalEdge]]] = {}
    for edge in edges:
        if direction in ("outgoing", "both"):
            adj.setdefault(edge.source_entity, []).append((edge.target_entity, edge))
        if direction in ("incoming", "both"):
            adj.setdefault(edge.target_entity, []).append((edge.source_entity, edge))
    visited, depths, traversed, queue = {root_entity}, {}, [], deque([(root_entity, 0)])
    while queue:
        node, depth = queue.popleft()
        if depth >= limit:
            continue
        for nxt, edge in adj.get(node, []):
            if nxt not in visited:
                visited.add(nxt)
                depths[nxt] = depth + 1
                traversed.append(edge)
                queue.append((nxt, depth + 1))
    affected = list(depths.keys())
    return BlastRadiusResult(
        root_entity=root_entity, tenant_id=_norm_tenant(tenant_id), max_depth=limit,
        depths=depths, affected_entities=affected, traversed_edges=traversed, total_impacted=len(affected),
    )


class InMemoryKGStore:
    """Tenant-isolated in-memory store for bi-temporal knowledge graph edges."""

    backend: str = "memory"

    def __init__(self) -> None:
        self._by_tenant: dict[str, list[BiTemporalEdge]] = {}

    def add_edge(self, tenant_id: str, source: str, relation: str, target: str, *, valid_from: datetime | None = None, valid_to: datetime | None = None, metadata: dict[str, Any] | None = None) -> BiTemporalEdge:
        edge = BiTemporalEdge(source_entity=source, relation=relation, target_entity=target, valid_from=_to_utc(valid_from), valid_to=_to_utc(valid_to) if valid_to else None, metadata=dict(metadata or {}))
        self._by_tenant.setdefault(_norm_tenant(tenant_id), []).append(edge)
        return edge

    def expire_edge(self, tenant_id: str, source: str, relation: str, target: str, *, valid_to: datetime | None = None) -> bool:
        ts, expired, edges = _to_utc(valid_to), False, self._by_tenant.get(_norm_tenant(tenant_id), [])
        for idx, edge in enumerate(edges):
            if (edge.source_entity, edge.relation, edge.target_entity) == (source, relation, target) and edge.valid_to is None:
                edges[idx] = edge.model_copy(update={"valid_to": ts})
                expired = True
        return expired

    def get_active_edges(self, tenant_id: str, *, as_of: datetime | None = None) -> list[BiTemporalEdge]:
        ts = _to_utc(as_of)
        return [e for e in self._by_tenant.get(_norm_tenant(tenant_id), []) if _to_utc(e.valid_from) <= ts and (e.valid_to is None or ts < _to_utc(e.valid_to))]

    def get_neighbors(self, tenant_id: str, entity: str, *, as_of: datetime | None = None) -> GraphNeighborsResponse:
        ts = _to_utc(as_of)
        matched = [e for e in self.get_active_edges(tenant_id, as_of=ts) if entity in (e.source_entity, e.target_entity)]
        return GraphNeighborsResponse(entity=entity, as_of=ts, edges=matched)

    def traverse_blast_radius(self, tenant_id: str, root_entity: str, max_depth: int = 3, *, as_of: datetime | None = None, direction: TraversalDirection = "outgoing") -> BlastRadiusResult:
        return bfs_blast_radius(self.get_active_edges(tenant_id, as_of=as_of), tenant_id=tenant_id, root_entity=root_entity, max_depth=max_depth, direction=direction)

    def clear(self, tenant_id: str | None = None) -> None:
        self._by_tenant.clear() if tenant_id is None else self._by_tenant.pop(_norm_tenant(tenant_id), None)


class PostgresKGStore(InMemoryKGStore):
    """PostgreSQL-backed `kg_edges` store with automatic `InMemoryKGStore` fallback."""

    def __init__(self, database_url: str | None = None, *, conn_factory: Callable[[], Any] | None = None) -> None:
        super().__init__()
        self.database_url = database_url or os.getenv("DATABASE_URL", "")
        self._conn_factory, self._pg_ready = conn_factory, False
        if self.database_url or self._conn_factory is not None:
            try:
                with self._connect() as conn, conn.cursor() as cur:
                    for stmt in KG_EDGES_DDL:
                        cur.execute(stmt)
                    conn.commit()
                self._pg_ready = True
            except Exception as exc:
                logger.warning("PostgresKGStore unavailable (%s); using InMemoryKGStore fallback", exc)

    @property
    def backend(self) -> str:  # type: ignore[override]
        return "postgres" if self._pg_ready else "memory"

    def _connect(self) -> Any:
        if self._conn_factory is not None:
            return self._conn_factory()
        import psycopg

        return psycopg.connect(self.database_url)

    def add_edge(self, tenant_id: str, source: str, relation: str, target: str, *, valid_from: datetime | None = None, valid_to: datetime | None = None, metadata: dict[str, Any] | None = None) -> BiTemporalEdge:
        if not self._pg_ready:
            return super().add_edge(tenant_id, source, relation, target, valid_from=valid_from, valid_to=valid_to, metadata=metadata)
        edge = BiTemporalEdge(source_entity=source, relation=relation, target_entity=target, valid_from=_to_utc(valid_from), valid_to=_to_utc(valid_to) if valid_to else None, metadata=dict(metadata or {}))
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                "INSERT INTO kg_edges (id, tenant_id, source_entity, relation, target_entity, valid_from, valid_to, metadata_json) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                (f"kge_{uuid4().hex[:12]}", _norm_tenant(tenant_id), edge.source_entity, edge.relation, edge.target_entity, edge.valid_from, edge.valid_to, json.dumps(edge.metadata, ensure_ascii=False)),
            )
            conn.commit()
        return edge

    def expire_edge(self, tenant_id: str, source: str, relation: str, target: str, *, valid_to: datetime | None = None) -> bool:
        if not self._pg_ready:
            return super().expire_edge(tenant_id, source, relation, target, valid_to=valid_to)
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("UPDATE kg_edges SET valid_to = %s WHERE tenant_id = %s AND source_entity = %s AND relation = %s AND target_entity = %s AND valid_to IS NULL", (_to_utc(valid_to), _norm_tenant(tenant_id), source, relation, target))
            conn.commit()
            return bool(cur.rowcount)

    def get_active_edges(self, tenant_id: str, *, as_of: datetime | None = None) -> list[BiTemporalEdge]:
        if not self._pg_ready:
            return super().get_active_edges(tenant_id, as_of=as_of)
        ts = _to_utc(as_of)
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT source_entity, relation, target_entity, valid_from, valid_to, metadata_json FROM kg_edges WHERE tenant_id = %s AND valid_from <= %s AND (valid_to IS NULL OR valid_to > %s)", (_norm_tenant(tenant_id), ts, ts))
            rows = cur.fetchall()
        return [BiTemporalEdge(source_entity=r[0], relation=r[1], target_entity=r[2], valid_from=_to_utc(r[3]), valid_to=_to_utc(r[4]) if r[4] else None, metadata=json.loads(r[5]) if isinstance(r[5], str) else dict(r[5] or {})) for r in rows]


def create_kg_store(database_url: str | None = None) -> PostgresKGStore | InMemoryKGStore:
    url = database_url if database_url is not None else os.getenv("DATABASE_URL", "")
    return PostgresKGStore(database_url=url) if url else InMemoryKGStore()
