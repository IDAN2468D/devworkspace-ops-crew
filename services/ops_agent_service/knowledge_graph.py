"""Phase 7 Bi-Temporal Knowledge Graph (`valid_from` / `valid_to`) for Ops topology."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from shared.schemas_phase7 import BiTemporalEdge, GraphNeighborsResponse


def _to_utc(dt: datetime | None) -> datetime:
    if dt is None:
        return datetime.now(UTC)
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


class BiTemporalKnowledgeGraph:
    """In-memory bi-temporal graph linking Service <-> Repo <-> Owner <-> SPEC <-> Incident."""

    def __init__(self) -> None:
        self._edges: list[BiTemporalEdge] = []

    def add_edge(
        self,
        source: str,
        relation: str,
        target: str,
        *,
        valid_from: datetime | None = None,
        valid_to: datetime | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> BiTemporalEdge:
        """Append a bi-temporal edge with normalized UTC validity timestamps."""
        edge = BiTemporalEdge(
            source_entity=source,
            relation=relation,
            target_entity=target,
            valid_from=_to_utc(valid_from),
            valid_to=_to_utc(valid_to) if valid_to is not None else None,
            metadata=dict(metadata or {}),
        )
        self._edges.append(edge)
        return edge

    def expire_edge(
        self,
        source: str,
        relation: str,
        target: str,
        *,
        valid_to: datetime | None = None,
    ) -> bool:
        """Close active edge(s) matching (source, relation, target) at `valid_to`."""
        ts = _to_utc(valid_to)
        expired = False
        for idx, edge in enumerate(self._edges):
            if (
                edge.source_entity == source
                and edge.relation == relation
                and edge.target_entity == target
                and edge.valid_to is None
            ):
                self._edges[idx] = edge.model_copy(update={"valid_to": ts})
                expired = True
        return expired

    def get_neighbors(
        self,
        entity: str,
        *,
        as_of: datetime | None = None,
    ) -> GraphNeighborsResponse:
        """Return edges incident to `entity` active at timestamp `as_of`."""
        ts = _to_utc(as_of)
        matched = [
            edge
            for edge in self._edges
            if (edge.source_entity == entity or edge.target_entity == entity)
            and _to_utc(edge.valid_from) <= ts
            and (edge.valid_to is None or ts < _to_utc(edge.valid_to))
        ]
        return GraphNeighborsResponse(entity=entity, as_of=ts, edges=matched)

    def clear(self) -> None:
        self._edges.clear()

    def seed_default_topology(self, *, valid_from: datetime | None = None) -> int:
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
            self.add_edge(src, rel, dst, valid_from=ts, metadata={"seeded": True})
        return len(defaults)


knowledge_graph = BiTemporalKnowledgeGraph()
knowledge_graph.seed_default_topology()
