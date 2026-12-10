"""Phase 10.3 MCP Tools: get_service_scorecard, get_blast_radius, compile_playbook."""

from __future__ import annotations

from collections import deque
from datetime import UTC, datetime
from typing import Any, Literal

from services.ops_agent_service.knowledge_graph import BiTemporalKnowledgeGraph, knowledge_graph
from services.ops_agent_service.playbook_compiler import (
    build_playbook_hitl_payload,
    compile_nl_to_playbook,
    export_playbook,
)
from services.ops_agent_service.service_catalog import (
    MICROSERVICES,
    ServiceCatalog,
    service_catalog,
    suggest_remediation,
)

READ_ONLY_ROLES: tuple[str, ...] = ("viewer", "developer", "admin")
DEV_ADMIN_ROLES: tuple[str, ...] = ("developer", "admin")


async def get_service_scorecard(
    service_name: str = "all", repo_root: str | None = None, *, catalog: ServiceCatalog | None = None
) -> dict[str, Any]:
    """Return production-readiness ServiceScorecard(s) for one or all 10 microservices."""
    cat, target, now = catalog or service_catalog, (service_name or "all").strip(), datetime.now(UTC).isoformat()
    if target.lower() in {"all", "*"}:
        cards = cat.list_scorecards(repo_root=repo_root)
        tiers = {"Gold": 0, "Silver": 0, "Bronze": 0, "NeedsAction": 0}
        for c in cards:
            tiers[c.tier] += 1
        return {"status": "success", "total_services": len(MICROSERVICES), "tier_summary": tiers,
                "scorecards": [c.model_dump(mode="json") for c in cards], "evaluated_at": now}
    card = cat.get_scorecard(target, repo_root=repo_root)
    return {"status": "success", "scorecard": card.model_dump(mode="json"),
            "remediation": suggest_remediation(card), "evaluated_at": now}


def _bfs_blast_radius(
    graph: BiTemporalKnowledgeGraph, entity: str, max_depth: int
) -> tuple[dict[int, list[str]], list[dict[str, Any]]]:
    visited, queue = {entity}, deque([(entity, 0)])
    hops: dict[int, list[str]] = {}
    edges_seen: list[dict[str, Any]] = []
    while queue:
        current, depth = queue.popleft()
        if depth >= max_depth:
            continue
        for edge in graph.get_neighbors(current).edges:
            neighbor = edge.target_entity if edge.source_entity == current else edge.source_entity
            edges_seen.append({"source": edge.source_entity, "relation": edge.relation, "target": edge.target_entity, "depth": depth + 1})
            if neighbor not in visited:
                visited.add(neighbor)
                hops.setdefault(depth + 1, []).append(neighbor)
                queue.append((neighbor, depth + 1))
    return hops, edges_seen


async def get_blast_radius(
    entity: str,
    max_depth: int = 3,
    tenant_id: str = "default",
    *,
    graph: BiTemporalKnowledgeGraph | None = None,
) -> dict[str, Any]:
    """Compute multi-hop BFS blast radius around `entity` in the Knowledge Graph."""
    target = (entity or "").strip()
    if not target:
        raise ValueError("entity cannot be empty")
    depth = max(1, min(5, int(max_depth)))
    kg = graph or knowledge_graph
    if hasattr(kg, "traverse_blast_radius"):
        raw = kg.traverse_blast_radius(tenant_id, target, max_depth=depth)  # type: ignore[attr-defined]
        data = raw.model_dump(mode="json") if hasattr(raw, "model_dump") else dict(raw)
        impacted = data.get("impacted_entities", data.get("affected_entities", []))
        return {
            "status": "success",
            "entity": target,
            "tenant_id": tenant_id,
            "max_depth": depth,
            "total_impacted": data.get("total_impacted", len(impacted)),
            "impacted_entities": impacted,
            **{k: v for k, v in data.items() if k not in {"entity", "tenant_id", "max_depth", "total_impacted", "impacted_entities"}},
        }

    hops, edges = _bfs_blast_radius(kg, target, depth)
    impacted = [node for lvl in sorted(hops) for node in hops[lvl]]
    return {
        "status": "success",
        "entity": target,
        "tenant_id": tenant_id,
        "max_depth": depth,
        "total_impacted": len(impacted),
        "impacted_entities": impacted,
        "hops": {str(k): v for k, v in hops.items()},
        "edges_traversed": len(edges),
        "edges": edges,
    }


async def compile_playbook(
    description: str, tenant_id: str = "default", fmt: Literal["yaml", "json"] = "yaml", requested_by: str = "mcp"
) -> dict[str, Any]:
    """Compile a natural-language playbook into a validated DAG + HITL activation payload."""
    dag = compile_nl_to_playbook(description, tenant_id=tenant_id, enabled=False)
    return {"status": "success", "playbook": dag.model_dump(mode="json"), "format": fmt,
            "exported": export_playbook(dag, fmt=fmt),
            "hitl_activation": build_playbook_hitl_payload(dag, requested_by=requested_by)}


CATALOG_TOOL_SPECS: dict[str, dict[str, Any]] = {
    "get_service_scorecard": {
        "fn": get_service_scorecard,
        "description": "Compute Gold/Silver/Bronze/NeedsAction readiness scorecard for one or all 10 microservices",
        "inputSchema": {
            "type": "object",
            "properties": {"service_name": {"type": "string", "default": "all"}, "repo_root": {"type": "string"}},
            "required": [],
        },
        "required_roles": READ_ONLY_ROLES,
    },
    "get_blast_radius": {
        "fn": get_blast_radius,
        "description": "Traverse the Bi-Temporal Knowledge Graph via Multi-Hop BFS to calculate service blast radius",
        "inputSchema": {
            "type": "object",
            "properties": {
                "entity": {"type": "string"},
                "max_depth": {"type": "integer", "default": 3, "minimum": 1, "maximum": 5},
                "tenant_id": {"type": "string", "default": "default"},
            },
            "required": ["entity"],
        },
        "required_roles": READ_ONLY_ROLES,
    },
    "compile_playbook": {
        "fn": compile_playbook,
        "description": "Compile a Hebrew/English natural-language automation into a validated PlaybookDAG with HITL MEDIUM payload",
        "inputSchema": {
            "type": "object",
            "properties": {
                "description": {"type": "string"},
                "tenant_id": {"type": "string", "default": "default"},
                "fmt": {"type": "string", "enum": ["yaml", "json"], "default": "yaml"},
            },
            "required": ["description"],
        },
        "required_roles": DEV_ADMIN_ROLES,
    },
}
