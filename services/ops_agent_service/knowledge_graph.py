"""Phase 7/10.2 Bi-Temporal Knowledge Graph (`valid_from` / `valid_to`) backed by `kg_store.py`."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from services.ops_agent_service.kg_store import (
    BlastRadiusResult,
    InMemoryKGStore,
    PostgresKGStore,
    TraversalDirection,
    create_kg_store,
)
from shared.schemas_phase7 import BiTemporalEdge, GraphNeighborsResponse


def _to_utc(dt: datetime | None) -> datetime:
    if dt is None:
        return datetime.now(UTC)
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


class BiTemporalKnowledgeGraph:
    """Bi-temporal graph linking Service <-> Repo <-> Owner <-> SPEC <-> Incident with Postgres/InMemory store."""

    def __init__(
        self,
        store: PostgresKGStore | InMemoryKGStore | None = None,
        *,
        database_url: str | None = None,
        default_tenant_id: str = "default",
    ) -> None:
        self._store: PostgresKGStore | InMemoryKGStore = (
            store if store is not None else create_kg_store(database_url=database_url)
        )
        self.default_tenant_id = default_tenant_id

    @property
    def backend(self) -> str:
        return self._store.backend

    @property
    def store(self) -> PostgresKGStore | InMemoryKGStore:
        return self._store

    def add_edge(
        self,
        source: str,
        relation: str,
        target: str,
        *,
        valid_from: datetime | None = None,
        valid_to: datetime | None = None,
        metadata: dict[str, Any] | None = None,
        tenant_id: str | None = None,
    ) -> BiTemporalEdge:
        """Append a bi-temporal edge with normalized UTC validity timestamps."""
        return self._store.add_edge(
            tenant_id or self.default_tenant_id,
            source,
            relation,
            target,
            valid_from=valid_from,
            valid_to=valid_to,
            metadata=metadata,
        )

    def expire_edge(
        self,
        source: str,
        relation: str,
        target: str,
        *,
        valid_to: datetime | None = None,
        tenant_id: str | None = None,
    ) -> bool:
        """Close active edge(s) matching (source, relation, target) at `valid_to`."""
        return self._store.expire_edge(
            tenant_id or self.default_tenant_id,
            source,
            relation,
            target,
            valid_to=valid_to,
        )

    def get_neighbors(
        self,
        entity: str,
        *,
        as_of: datetime | None = None,
        tenant_id: str | None = None,
    ) -> GraphNeighborsResponse:
        """Return edges incident to `entity` active at timestamp `as_of`."""
        return self._store.get_neighbors(tenant_id or self.default_tenant_id, entity, as_of=as_of)

    def traverse_blast_radius(
        self,
        tenant_id: str,
        root_entity: str,
        max_depth: int = 3,
        *,
        as_of: datetime | None = None,
        direction: TraversalDirection = "outgoing",
    ) -> BlastRadiusResult:
        """Run tenant-isolated multi-hop BFS blast-radius traversal up to `max_depth`."""
        return self._store.traverse_blast_radius(
            tenant_id,
            root_entity,
            max_depth=max_depth,
            as_of=as_of,
            direction=direction,
        )

    def clear(self, tenant_id: str | None = None) -> None:
        self._store.clear(tenant_id=tenant_id)

    def seed_default_topology(self, *, valid_from: datetime | None = None, tenant_id: str | None = None) -> int:
        """Populate default DevWorkspace Ops Crew Service/Repo/Owner/SPEC/Incident links."""
        ts = _to_utc(valid_from) if valid_from is not None else datetime(2026, 1, 1, tzinfo=UTC)
        defaults = [
            ("service:ops-agent-service", "lives_in", "repo:devworkspace-ops-crew"),
            ("service:api-gateway", "lives_in", "repo:devworkspace-ops-crew"),
            ("service:hitl-service", "lives_in", "repo:devworkspace-ops-crew"),
            ("service:mcp-server-service", "lives_in", "repo:devworkspace-ops-crew"),
            ("service:ops-agent-service", "owned_by", "owner:platform-team"),
            ("service:api-gateway", "owned_by", "owner:platform-team"),
            ("service:ops-agent-service", "governed_by", "spec:SPEC_PHASE7.md"),
            ("service:api-gateway", "governed_by", "spec:SPEC_PHASE7.md"),
            ("incident:inc_baseline_001", "impacts", "service:ops-agent-service"),
        ]
        for src, rel, dst in defaults:
            self.add_edge(src, rel, dst, valid_from=ts, metadata={"seeded": True}, tenant_id=tenant_id)
        return len(defaults)


knowledge_graph = BiTemporalKnowledgeGraph()
knowledge_graph.seed_default_topology()
