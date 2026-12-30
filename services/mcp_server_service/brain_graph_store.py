"""Tenant-isolated local SQLite knowledge graph store with bounded BFS (Phase 43)."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from collections import deque
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

from shared.schemas_phase43_second_brain import (
    BRAIN_DEPTH_EXCEEDED,
    BRAIN_INVALID_INPUT,
    BRAIN_NOT_FOUND,
    MAX_DEPTH,
    MAX_NODES,
    GraphEdge,
    GraphNode,
    GraphPathResult,
    SecondBrainError,
)

_NODES_DDL = "CREATE TABLE IF NOT EXISTS nodes (node_id TEXT, tenant_id TEXT, label TEXT, node_type TEXT, summary TEXT, source_url TEXT, metadata_json TEXT, untrusted_data TEXT, masked_json TEXT, created_at TEXT, updated_at TEXT, PRIMARY KEY (tenant_id, node_id))"
_EDGES_DDL = "CREATE TABLE IF NOT EXISTS edges (edge_id TEXT, tenant_id TEXT, source_node_id TEXT, target_node_id TEXT, relation TEXT, weight REAL, polarity TEXT, confidence REAL, metadata_json TEXT, created_at TEXT, PRIMARY KEY (tenant_id, edge_id))"
_OPPOSITE_PAIRS = (("supports", "contradicts"), ("likes", "dislikes"), ("enabled", "disabled"), ("is", "is_not"), ("allows", "blocks"), ("depends_on", "conflicts_with"), ("true", "false"), ("active", "deprecated"))
_OPPOSITE_MAP: dict[str, str] = {a: b for p in _OPPOSITE_PAIRS for a, b in (p, (p[1], p[0]))}

def _norm_tenant(tenant_id: str | None) -> str: return (tenant_id or "default").strip() or "default"
def _now_iso() -> str: return datetime.now(UTC).isoformat()
def _jload(raw: str | None, fallback: Any) -> Any:
    try: return json.loads(raw) if raw else fallback  # noqa: E701
    except (TypeError, ValueError): return fallback  # noqa: E701

def _row_to_node(r: sqlite3.Row) -> GraphNode:
    return GraphNode(node_id=r["node_id"], tenant_id=r["tenant_id"], label=r["label"], node_type=r["node_type"], summary=r["summary"], source_url=r["source_url"], metadata=_jload(r["metadata_json"], {}), untrusted_data=r["untrusted_data"] or "", masked_entities=_jload(r["masked_json"], []), created_at=r["created_at"], updated_at=r["updated_at"])

def _row_to_edge(r: sqlite3.Row) -> GraphEdge:
    return GraphEdge(edge_id=r["edge_id"], tenant_id=r["tenant_id"], source_node_id=r["source_node_id"], target_node_id=r["target_node_id"], relation=r["relation"], weight=float(r["weight"] or 1.0), polarity=r["polarity"] or "neutral", confidence=float(r["confidence"] or 1.0), metadata=_jload(r["metadata_json"], {}), created_at=r["created_at"])

class BrainGraphStore:
    """100% local SQLite knowledge graph with strict tenant_id isolation."""

    def __init__(self, db_path: str | None = None) -> None:
        self.db_path = db_path or os.getenv("SECOND_BRAIN_DB_PATH", "data/second_brain.sqlite3")
        self._lock = threading.Lock()
        if self.db_path != ":memory:": Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)  # noqa: E701
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock, self._conn:
            for ddl in (_NODES_DDL, _EDGES_DDL, "CREATE INDEX IF NOT EXISTS idx_brain_nodes_t ON nodes (tenant_id)", "CREATE INDEX IF NOT EXISTS idx_brain_edges_t ON edges (tenant_id, source_node_id, target_node_id)"):
                self._conn.execute(ddl)

    def upsert_node(self, tenant_id: str, node_id: str, label: str, *, node_type: str = "concept", summary: str = "", source_url: str | None = None, metadata: dict[str, Any] | None = None, untrusted_data: str = "", masked_entities: list[str] | None = None, created_at: str | None = None) -> GraphNode:
        tid, nid, now = _norm_tenant(tenant_id), node_id.strip(), _now_iso()
        if not nid: raise SecondBrainError("node_id is required.", code=BRAIN_INVALID_INPUT, status_code=400)  # noqa: E701
        with self._lock, self._conn:
            prev = self._conn.execute("SELECT created_at FROM nodes WHERE tenant_id = ? AND node_id = ?", (tid, nid)).fetchone()
            ctime = created_at or (prev["created_at"] if prev else now)
            self._conn.execute("INSERT OR REPLACE INTO nodes VALUES (?,?,?,?,?,?,?,?,?,?,?)", (nid, tid, label or nid, node_type, summary, source_url, json.dumps(metadata or {}), untrusted_data, json.dumps(masked_entities or []), ctime, now))
            row = self._conn.execute("SELECT * FROM nodes WHERE tenant_id = ? AND node_id = ?", (tid, nid)).fetchone()
        return _row_to_node(row)

    def get_node(self, tenant_id: str, node_id: str) -> GraphNode | None:
        with self._lock: row = self._conn.execute("SELECT * FROM nodes WHERE tenant_id = ? AND node_id = ?", (_norm_tenant(tenant_id), node_id.strip())).fetchone()  # noqa: E701
        return _row_to_node(row) if row else None

    def add_edge(self, tenant_id: str, source_node_id: str, target_node_id: str, relation: str = "related_to", *, edge_id: str | None = None, weight: float = 1.0, polarity: str = "neutral", confidence: float = 1.0, metadata: dict[str, Any] | None = None, created_at: str | None = None) -> GraphEdge:
        tid, eid = _norm_tenant(tenant_id), (edge_id or f"edge-{uuid4().hex[:10]}").strip()
        pol = polarity if polarity in ("positive", "negative", "neutral") else "neutral"
        rel, ctime = (relation or "related_to").strip().lower(), created_at or _now_iso()
        with self._lock, self._conn:
            self._conn.execute("INSERT OR REPLACE INTO edges VALUES (?,?,?,?,?,?,?,?,?,?)", (eid, tid, source_node_id.strip(), target_node_id.strip(), rel, float(weight), pol, float(confidence), json.dumps(metadata or {}), ctime))
            row = self._conn.execute("SELECT * FROM edges WHERE tenant_id = ? AND edge_id = ?", (tid, eid)).fetchone()
        return _row_to_edge(row)

    def query_nodes(self, tenant_id: str, query: str = "", *, limit_nodes: int = 20) -> list[GraphNode]:
        tid, lim, q = _norm_tenant(tenant_id), max(1, min(int(limit_nodes), MAX_NODES)), (query or "").strip().lower()
        with self._lock:
            if q:
                like = f"%{q}%"
                rows = self._conn.execute("SELECT * FROM nodes WHERE tenant_id = ? AND (LOWER(node_id) LIKE ? OR LOWER(label) LIKE ? OR LOWER(summary) LIKE ? OR LOWER(node_type) LIKE ?) ORDER BY updated_at DESC, node_id ASC LIMIT ?", (tid, like, like, like, like, lim)).fetchall()
            else:
                rows = self._conn.execute("SELECT * FROM nodes WHERE tenant_id = ? ORDER BY updated_at DESC, node_id ASC LIMIT ?", (tid, lim)).fetchall()
        return [_row_to_node(r) for r in rows]

    def list_edges(self, tenant_id: str, *, limit_edges: int = 200) -> list[GraphEdge]:
        with self._lock: rows = self._conn.execute("SELECT * FROM edges WHERE tenant_id = ? ORDER BY created_at DESC, edge_id ASC LIMIT ?", (_norm_tenant(tenant_id), max(1, int(limit_edges)))).fetchall()  # noqa: E701
        return [_row_to_edge(r) for r in rows]

    def find_path(self, tenant_id: str, source_node_id: str, target_node_id: str, *, depth: int = 2, max_nodes: int = MAX_NODES) -> GraphPathResult:
        if depth > MAX_DEPTH: raise SecondBrainError(f"{BRAIN_DEPTH_EXCEEDED}: depth {depth} exceeds MAX_DEPTH={MAX_DEPTH}.", code=BRAIN_DEPTH_EXCEEDED, status_code=400)  # noqa: E701
        if depth < 0: raise SecondBrainError("depth must be >= 0.", code=BRAIN_INVALID_INPUT, status_code=400)  # noqa: E701
        tid, src, dst, cap = _norm_tenant(tenant_id), source_node_id.strip(), target_node_id.strip(), max(1, min(int(max_nodes), MAX_NODES))
        nodes_map = {n.node_id: n for n in (self.get_node(tid, src), self.get_node(tid, dst)) if n}
        if src not in nodes_map or dst not in nodes_map: return GraphPathResult(source_node_id=src, target_node_id=dst, found=False, depth=0, visited_count=len(nodes_map))  # noqa: E701
        if src == dst: return GraphPathResult(source_node_id=src, target_node_id=dst, found=True, depth=0, node_ids=[src], nodes=[nodes_map[src]], visited_count=1)  # noqa: E701
        adj: dict[str, list[GraphEdge]] = {}
        for edge in self.list_edges(tid, limit_edges=500): adj.setdefault(edge.source_node_id, []).append(edge); adj.setdefault(edge.target_node_id, []).append(edge)  # noqa: E701,E702
        queue, visited, truncated = deque([(src, [src], [])]), {src}, False
        while queue:
            cur, nids, p_edges = queue.popleft()
            if len(p_edges) >= depth: continue  # noqa: E701
            for edge in adj.get(cur, ()):
                nxt = edge.target_node_id if edge.source_node_id == cur else edge.source_node_id
                if nxt in visited: continue  # noqa: E701
                if nxt == dst:
                    p_ids = [*nids, nxt]
                    p_nodes = [n for i in p_ids if (n := nodes_map.get(i) or self.get_node(tid, i)) is not None]
                    return GraphPathResult(source_node_id=src, target_node_id=dst, found=True, depth=len(p_edges) + 1, node_ids=p_ids, nodes=p_nodes, edges=[*p_edges, edge], visited_count=min(len(visited) + 1, cap), truncated=truncated or len(visited) >= cap)
                if len(visited) >= cap: truncated = True; continue  # noqa: E701,E702
                visited.add(nxt); queue.append((nxt, [*nids, nxt], [*p_edges, edge]))  # noqa: E702
        return GraphPathResult(source_node_id=src, target_node_id=dst, found=False, depth=0, visited_count=len(visited), truncated=truncated)

    def find_contradictions(self, tenant_id: str) -> list[dict[str, Any]]:
        tid, conflicts, seen = _norm_tenant(tenant_id), [], set()
        by_pair: dict[tuple[str, str], list[GraphEdge]] = {}
        for edge in self.list_edges(tid, limit_edges=500): by_pair.setdefault((edge.source_node_id, edge.target_node_id), []).append(edge)  # noqa: E701
        for (src, dst), pair_edges in by_pair.items():
            for i, ea in enumerate(pair_edges):
                for eb in pair_edges[i + 1 :]:
                    ra, rb = ea.relation.lower(), eb.relation.lower()
                    opposite = _OPPOSITE_MAP.get(ra) == rb or (ra == rb and {ea.polarity, eb.polarity} == {"positive", "negative"})
                    if opposite and (key := (src, dst, *sorted((ea.edge_id, eb.edge_id)))) not in seen:
                        seen.add(key); conflicts.append({"type": "opposite_predicate", "source_node_id": src, "target_node_id": dst, "relations": [ea.relation, eb.relation], "edge_ids": [ea.edge_id, eb.edge_id], "reason": f"Conflicting edges '{ea.relation}' vs '{eb.relation}'"})  # noqa: E702
        with self._lock: n_rows = self._conn.execute("SELECT * FROM nodes WHERE tenant_id = ?", (tid,)).fetchall()  # noqa: E701
        by_label: dict[str, list[GraphNode]] = {}
        for node in (_row_to_node(r) for r in n_rows): by_label.setdefault(node.label.strip().lower(), []).append(node)  # noqa: E701
        for lbl, grp in by_label.items():
            for key_name in ("value", "status"):
                vals = {str(n.metadata[key_name]) for n in grp if key_name in n.metadata and n.metadata[key_name] is not None}
                if len(vals) > 1: conflicts.append({"type": "metadata_conflict", "label": lbl, "field": key_name, "node_ids": [n.node_id for n in grp], "values": sorted(vals), "reason": f"Conflicting '{key_name}' values for '{lbl}': {sorted(vals)}"})  # noqa: E701
        return conflicts

    def weekly_digest(self, tenant_id: str, *, days: int = 7) -> dict[str, Any]:
        tid, span = _norm_tenant(tenant_id), max(1, min(int(days), 365))
        cutoff = (datetime.now(UTC) - timedelta(days=span)).isoformat()
        with self._lock:
            n_rows = self._conn.execute("SELECT * FROM nodes WHERE tenant_id = ?", (tid,)).fetchall()
            e_rows = self._conn.execute("SELECT * FROM edges WHERE tenant_id = ?", (tid,)).fetchall()
        nodes, edges = [_row_to_node(r) for r in n_rows], [_row_to_edge(r) for r in e_rows]
        deg: dict[str, int] = {n.node_id: 0 for n in nodes}
        for e in edges: deg[e.source_node_id] = deg.get(e.source_node_id, 0) + 1; deg[e.target_node_id] = deg.get(e.target_node_id, 0) + 1  # noqa: E701,E702
        top_hubs = [{"node_id": nid, "degree": d} for nid, d in sorted(deg.items(), key=lambda kv: (-kv[1], kv[0]))[:5]]
        recent = [n.node_id for n in sorted(nodes, key=lambda n: n.created_at, reverse=True) if n.created_at >= cutoff][:10]
        contradictions = self.find_contradictions(tid)
        return {"tenant_id": tid, "days": span, "node_count": len(nodes), "edge_count": len(edges), "top_hubs": top_hubs, "recent_additions": recent, "open_contradictions": contradictions, "contradictions_count": len(contradictions)}

    def merge_nodes(self, tenant_id: str, merge_node_ids: list[str], *, target_node_id: str | None = None) -> dict[str, Any]:
        tid, ids = _norm_tenant(tenant_id), list(dict.fromkeys(i.strip() for i in merge_node_ids if i and i.strip()))
        if len(ids) < 2: raise SecondBrainError("merge_nodes requires at least 2 node_ids.", code=BRAIN_INVALID_INPUT, status_code=400)  # noqa: E701
        keep_id = target_node_id.strip() if target_node_id and target_node_id.strip() in ids else ids[0]
        if self.get_node(tid, keep_id) is None: raise SecondBrainError(f"Node '{keep_id}' not found.", code=BRAIN_NOT_FOUND, status_code=404)  # noqa: E701
        drop_ids = [i for i in ids if i != keep_id]
        with self._lock, self._conn:
            for did in drop_ids:
                self._conn.execute("UPDATE edges SET source_node_id = ? WHERE tenant_id = ? AND source_node_id = ?", (keep_id, tid, did))
                self._conn.execute("UPDATE edges SET target_node_id = ? WHERE tenant_id = ? AND target_node_id = ?", (keep_id, tid, did))
                self._conn.execute("DELETE FROM nodes WHERE tenant_id = ? AND node_id = ?", (tid, did))
        return {"kept_node_id": keep_id, "merged_node_ids": drop_ids}

    def prune_subgraph(self, tenant_id: str, node_id: str) -> dict[str, Any]:
        tid, nid = _norm_tenant(tenant_id), node_id.strip()
        if self.get_node(tid, nid) is None: raise SecondBrainError(f"Node '{nid}' not found.", code=BRAIN_NOT_FOUND, status_code=404)  # noqa: E701
        with self._lock, self._conn:
            cur_e = self._conn.execute("DELETE FROM edges WHERE tenant_id = ? AND (source_node_id = ? OR target_node_id = ?)", (tid, nid, nid))
            cur_n = self._conn.execute("DELETE FROM nodes WHERE tenant_id = ? AND node_id = ?", (tid, nid))
        return {"pruned_node_id": nid, "deleted_nodes": cur_n.rowcount, "deleted_edges": cur_e.rowcount}

    def reset(self) -> None:
        with self._lock, self._conn: self._conn.execute("DELETE FROM edges"); self._conn.execute("DELETE FROM nodes")  # noqa: E701,E702

__all__ = ["BrainGraphStore"]
