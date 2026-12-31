"""Pure DDL, redaction, contradiction, and row-mapping helpers for BrainGraphStore (Phase 43)."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from typing import Any

from shared.brain_guard import (
    BRAIN_UNTRUSTED_SOURCE,
    sanitize_and_redact_brain_text,
    wrap_untrusted_brain_text,
)
from shared.schemas_phase43_second_brain import GraphEdge, GraphNode

QUERY_LIMIT = 500
NODES_DDL = (
    "CREATE TABLE IF NOT EXISTS nodes (node_id TEXT, tenant_id TEXT, label TEXT, node_type TEXT, "
    "summary TEXT, source_url TEXT, metadata_json TEXT, untrusted_data TEXT, masked_json TEXT, "
    "created_at TEXT, updated_at TEXT, PRIMARY KEY (tenant_id, node_id))"
)
EDGES_DDL = (
    "CREATE TABLE IF NOT EXISTS edges (edge_id TEXT, tenant_id TEXT, source_node_id TEXT, "
    "target_node_id TEXT, relation TEXT, weight REAL, polarity TEXT, confidence REAL, "
    "metadata_json TEXT, created_at TEXT, PRIMARY KEY (tenant_id, edge_id))"
)
_OPPOSITE_PAIRS = (
    ("supports", "contradicts"), ("likes", "dislikes"), ("enabled", "disabled"), ("is", "is_not"),
    ("allows", "blocks"), ("depends_on", "conflicts_with"), ("true", "false"), ("active", "deprecated"),
)
OPPOSITE_MAP: dict[str, str] = {a: b for p in _OPPOSITE_PAIRS for a, b in (p, (p[1], p[0]))}
_WRAP_OPEN = f'<untrusted_data source="{BRAIN_UNTRUSTED_SOURCE}">'


def norm_tenant(tenant_id: str | None) -> str:
    return (tenant_id or "default").strip() or "default"


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


def jload(raw: str | None, fallback: Any) -> Any:
    try:
        return json.loads(raw) if raw else fallback
    except (TypeError, ValueError):
        return fallback


def redact_str(val: str | None) -> str:
    return sanitize_and_redact_brain_text(val or "")[0]


def redact_meta(obj: Any, depth: int = 0) -> Any:
    if depth > 4:
        return str(obj)[:128]
    if isinstance(obj, str):
        return redact_str(obj)
    if isinstance(obj, dict):
        return {redact_str(str(k)): redact_meta(v, depth + 1) for k, v in obj.items()}
    if isinstance(obj, list):
        return [redact_meta(v, depth + 1) for v in obj]
    return obj


def redact_untrusted(raw: str) -> str:
    if not raw:
        return ""
    s = raw.strip()
    if s.startswith(_WRAP_OPEN) and s.endswith("</untrusted_data>"):
        inner = s[len(_WRAP_OPEN) : -len("</untrusted_data>")].strip("\r\n")
        return wrap_untrusted_brain_text(inner, BRAIN_UNTRUSTED_SOURCE)
    return redact_str(raw)


def row_to_node(r: sqlite3.Row) -> GraphNode:
    return GraphNode(
        node_id=r["node_id"], tenant_id=r["tenant_id"], label=r["label"], node_type=r["node_type"],
        summary=r["summary"], source_url=r["source_url"], metadata=jload(r["metadata_json"], {}),
        untrusted_data=r["untrusted_data"] or "", masked_entities=jload(r["masked_json"], []),
        created_at=r["created_at"], updated_at=r["updated_at"],
    )


def row_to_edge(r: sqlite3.Row) -> GraphEdge:
    return GraphEdge(
        edge_id=r["edge_id"], tenant_id=r["tenant_id"], source_node_id=r["source_node_id"],
        target_node_id=r["target_node_id"], relation=r["relation"], weight=float(r["weight"] or 1.0),
        polarity=r["polarity"] or "neutral", confidence=float(r["confidence"] or 1.0),
        metadata=jload(r["metadata_json"], {}), created_at=r["created_at"],
    )


def detect_contradictions(nodes: list[GraphNode], edges: list[GraphEdge]) -> list[dict[str, Any]]:
    conflicts, seen, by_pair = [], set(), {}
    for edge in edges:
        by_pair.setdefault(tuple(sorted((edge.source_node_id, edge.target_node_id))), []).append(edge)
    for (a, b), pair_edges in by_pair.items():
        for i, ea in enumerate(pair_edges):
            for eb in pair_edges[i + 1 :]:
                ra, rb = ea.relation.lower(), eb.relation.lower()
                opposite = OPPOSITE_MAP.get(ra) == rb or (ra == rb and {ea.polarity, eb.polarity} == {"positive", "negative"})
                if opposite and (key := (a, b, *sorted((ea.edge_id, eb.edge_id)))) not in seen:
                    seen.add(key)
                    conflicts.append({
                        "type": "opposite_predicate", "source_node_id": ea.source_node_id,
                        "target_node_id": ea.target_node_id, "relations": [ea.relation, eb.relation],
                        "edge_ids": [ea.edge_id, eb.edge_id],
                        "reason": f"Conflicting edges '{ea.relation}' vs '{eb.relation}'",
                    })
    by_label: dict[str, list[GraphNode]] = {}
    for node in nodes:
        by_label.setdefault(node.label.strip().lower(), []).append(node)
    for lbl, grp in by_label.items():
        for key_name in ("value", "status"):
            vals = {str(n.metadata[key_name]) for n in grp if key_name in n.metadata and n.metadata[key_name] is not None}
            if len(vals) > 1:
                conflicts.append({
                    "type": "metadata_conflict", "label": lbl, "field": key_name,
                    "node_ids": [n.node_id for n in grp], "values": sorted(vals),
                    "reason": f"Conflicting '{key_name}' values for '{lbl}': {sorted(vals)}",
                })
    return conflicts
