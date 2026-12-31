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

from services.mcp_server_service import brain_graph_helpers as h
from shared import schemas_phase43_second_brain as s
from shared.brain_guard import parse_strict_depth


class BrainGraphStore:
    """100% local SQLite knowledge graph with strict tenant_id isolation."""

    def __init__(self, db_path: str | None = None) -> None:
        self.db_path = db_path or os.getenv("SECOND_BRAIN_DB_PATH", "data/second_brain.sqlite3")
        self._lock = threading.Lock()
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self.last_truncated: dict[str, bool] = {}
        with self._lock, self._conn:
            for ddl in (h.NODES_DDL, h.EDGES_DDL, "CREATE INDEX IF NOT EXISTS idx_brain_nodes_t ON nodes (tenant_id)", "CREATE INDEX IF NOT EXISTS idx_brain_edges_t ON edges (tenant_id, source_node_id, target_node_id)"):
                self._conn.execute(ddl)

    def upsert_node(self, tenant_id: str, node_id: str, label: str, *, node_type: str = "concept", summary: str = "", source_url: str | None = None, metadata: dict[str, Any] | None = None, untrusted_data: str = "", masked_entities: list[str] | None = None, created_at: str | None = None) -> s.GraphNode:
        tid, nid, now = h.norm_tenant(tenant_id), node_id.strip(), h.now_iso()
        if not nid:
            raise s.SecondBrainError("node_id is required.", code=s.BRAIN_INVALID_INPUT, status_code=400)
        vals = (h.redact_str(label or nid), h.redact_str(node_type), h.redact_str(summary), h.redact_str(source_url) if source_url is not None else None, json.dumps(h.redact_meta(metadata or {})), h.redact_untrusted(untrusted_data), json.dumps(masked_entities or []))
        with self._lock, self._conn:
            prev = self._conn.execute("SELECT created_at FROM nodes WHERE tenant_id = ? AND node_id = ?", (tid, nid)).fetchone()
            self._conn.execute("INSERT OR REPLACE INTO nodes VALUES (?,?,?,?,?,?,?,?,?,?,?)", (nid, tid, *vals, created_at or (prev["created_at"] if prev else now), now))
            row = self._conn.execute("SELECT * FROM nodes WHERE tenant_id = ? AND node_id = ?", (tid, nid)).fetchone()
        return h.row_to_node(row)

    def get_node(self, tenant_id: str, node_id: str) -> s.GraphNode | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM nodes WHERE tenant_id = ? AND node_id = ?", (h.norm_tenant(tenant_id), node_id.strip())).fetchone()
        return h.row_to_node(row) if row else None

    def add_edge(self, tenant_id: str, source_node_id: str, target_node_id: str, relation: str = "related_to", *, edge_id: str | None = None, weight: float = 1.0, polarity: str = "neutral", confidence: float = 1.0, metadata: dict[str, Any] | None = None, created_at: str | None = None) -> s.GraphEdge:
        tid, eid, src, dst = h.norm_tenant(tenant_id), (edge_id or f"edge-{uuid4().hex[:10]}").strip(), source_node_id.strip(), target_node_id.strip()
        if self.get_node(tid, src) is None or self.get_node(tid, dst) is None:
            raise s.SecondBrainError("Edge endpoints must exist in the same tenant.", code=s.BRAIN_NOT_FOUND, status_code=404)
        pol = polarity if polarity in ("positive", "negative", "neutral") else "neutral"
        rel = h.redact_str(relation or "related_to").lower() or "related_to"
        with self._lock, self._conn:
            self._conn.execute("INSERT OR REPLACE INTO edges VALUES (?,?,?,?,?,?,?,?,?,?)", (eid, tid, src, dst, rel, float(weight), pol, float(confidence), json.dumps(h.redact_meta(metadata or {})), created_at or h.now_iso()))
            row = self._conn.execute("SELECT * FROM edges WHERE tenant_id = ? AND edge_id = ?", (tid, eid)).fetchone()
        return h.row_to_edge(row)

    def query_nodes(self, tenant_id: str, query: str = "", *, limit_nodes: int = 20) -> list[s.GraphNode]:
        tid, lim, q = h.norm_tenant(tenant_id), max(1, min(int(limit_nodes), s.MAX_NODES)), (query or "").strip().lower()
        with self._lock:
            if q:
                like = f"%{q}%"
                rows = self._conn.execute("SELECT * FROM nodes WHERE tenant_id = ? AND (LOWER(node_id) LIKE ? OR LOWER(label) LIKE ? OR LOWER(summary) LIKE ? OR LOWER(node_type) LIKE ?) ORDER BY updated_at DESC, node_id ASC LIMIT ?", (tid, like, like, like, like, lim)).fetchall()
            else:
                rows = self._conn.execute("SELECT * FROM nodes WHERE tenant_id = ? ORDER BY updated_at DESC, node_id ASC LIMIT ?", (tid, lim)).fetchall()
        return [h.row_to_node(r) for r in rows]

    def list_edges(self, tenant_id: str, *, limit_edges: int = 200) -> list[s.GraphEdge]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM edges WHERE tenant_id = ? ORDER BY created_at DESC, edge_id ASC LIMIT ?", (h.norm_tenant(tenant_id), max(1, int(limit_edges)))).fetchall()
        return [h.row_to_edge(r) for r in rows]

    def find_path(self, tenant_id: str, source_node_id: str, target_node_id: str, *, depth: int = 2, max_nodes: int = s.MAX_NODES) -> s.GraphPathResult:
        try:
            depth = parse_strict_depth(depth, s.MAX_DEPTH)
        except ValueError as exc:
            raise s.SecondBrainError(str(exc), code=s.BRAIN_DEPTH_EXCEEDED if s.BRAIN_DEPTH_EXCEEDED in str(exc) else s.BRAIN_INVALID_INPUT, status_code=400) from exc
        tid, src, dst, cap = h.norm_tenant(tenant_id), source_node_id.strip(), target_node_id.strip(), max(1, min(int(max_nodes), s.MAX_NODES))
        nodes_map = {n.node_id: n for n in (self.get_node(tid, src), self.get_node(tid, dst)) if n}
        if src not in nodes_map or dst not in nodes_map:
            return s.GraphPathResult(source_node_id=src, target_node_id=dst, found=False, depth=0, visited_count=len(nodes_map))
        if src == dst:
            return s.GraphPathResult(source_node_id=src, target_node_id=dst, found=True, depth=0, node_ids=[src], nodes=[nodes_map[src]], visited_count=1)
        adj, edges_raw = {}, self.list_edges(tid, limit_edges=h.QUERY_LIMIT + 1)
        truncated = len(edges_raw) > h.QUERY_LIMIT
        for edge in edges_raw[: h.QUERY_LIMIT]:
            adj.setdefault(edge.source_node_id, []).append(edge)
            adj.setdefault(edge.target_node_id, []).append(edge)
        queue, visited = deque([(src, [src], [])]), {src}
        while queue:
            cur, nids, p_edges = queue.popleft()
            if len(p_edges) >= depth:
                continue
            for edge in adj.get(cur, ()):
                nxt = edge.target_node_id if edge.source_node_id == cur else edge.source_node_id
                if nxt in visited:
                    continue
                if nxt == dst:
                    p_ids = [*nids, nxt]
                    p_nodes = [n for i in p_ids if (n := nodes_map.get(i) or self.get_node(tid, i)) is not None]
                    return s.GraphPathResult(source_node_id=src, target_node_id=dst, found=True, depth=len(p_edges) + 1, node_ids=p_ids, nodes=p_nodes, edges=[*p_edges, edge], visited_count=min(len(visited) + 1, cap), truncated=truncated or len(visited) >= cap)
                if len(visited) >= cap:
                    truncated = True
                    continue
                visited.add(nxt)
                queue.append((nxt, [*nids, nxt], [*p_edges, edge]))
        return s.GraphPathResult(source_node_id=src, target_node_id=dst, found=False, depth=0, visited_count=len(visited), truncated=truncated)

    def find_contradictions(self, tenant_id: str) -> list[dict[str, Any]]:
        tid, edges_raw = h.norm_tenant(tenant_id), self.list_edges(tenant_id, limit_edges=h.QUERY_LIMIT + 1)
        with self._lock:
            n_rows = self._conn.execute("SELECT * FROM nodes WHERE tenant_id = ? LIMIT ?", (tid, h.QUERY_LIMIT + 1)).fetchall()
        self.last_truncated[tid] = len(edges_raw) > h.QUERY_LIMIT or len(n_rows) > h.QUERY_LIMIT
        return h.detect_contradictions([h.row_to_node(r) for r in n_rows[: h.QUERY_LIMIT]], edges_raw[: h.QUERY_LIMIT])

    def weekly_digest(self, tenant_id: str, *, days: int = 7) -> dict[str, Any]:
        tid, span = h.norm_tenant(tenant_id), max(1, min(int(days), 365))
        cutoff = (datetime.now(UTC) - timedelta(days=span)).isoformat()
        with self._lock:
            n_rows = self._conn.execute("SELECT * FROM nodes WHERE tenant_id = ? LIMIT ?", (tid, h.QUERY_LIMIT + 1)).fetchall()
            e_rows = self._conn.execute("SELECT * FROM edges WHERE tenant_id = ? LIMIT ?", (tid, h.QUERY_LIMIT + 1)).fetchall()
        nodes, edges = [h.row_to_node(r) for r in n_rows[: h.QUERY_LIMIT]], [h.row_to_edge(r) for r in e_rows[: h.QUERY_LIMIT]]
        deg: dict[str, int] = {n.node_id: 0 for n in nodes}
        for e in edges:
            if e.source_node_id in deg: deg[e.source_node_id] += 1  # noqa: E701
            if e.target_node_id in deg: deg[e.target_node_id] += 1  # noqa: E701
        contradictions = h.detect_contradictions(nodes, edges)
        truncated = len(n_rows) > h.QUERY_LIMIT or len(e_rows) > h.QUERY_LIMIT
        self.last_truncated[tid] = truncated
        return {"tenant_id": tid, "days": span, "node_count": len(nodes), "edge_count": len(edges), "top_hubs": [{"node_id": nid, "degree": d} for nid, d in sorted(deg.items(), key=lambda kv: (-kv[1], kv[0]))[:5]], "recent_additions": [n.node_id for n in sorted(nodes, key=lambda n: n.created_at, reverse=True) if n.created_at >= cutoff][:10], "open_contradictions": contradictions, "contradictions_count": len(contradictions), "truncated": truncated}

    def merge_nodes(self, tenant_id: str, merge_node_ids: list[str], *, target_node_id: str | None = None) -> dict[str, Any]:
        tid, ids = h.norm_tenant(tenant_id), list(dict.fromkeys(i.strip() for i in merge_node_ids if i and i.strip()))
        if len(ids) < 2: raise s.SecondBrainError("merge_nodes requires at least 2 node_ids.", code=s.BRAIN_INVALID_INPUT, status_code=400)  # noqa: E701
        keep_id = target_node_id.strip() if target_node_id and target_node_id.strip() in ids else ids[0]
        for check_id in ids:
            if self.get_node(tid, check_id) is None: raise s.SecondBrainError(f"Node '{check_id}' not found.", code=s.BRAIN_NOT_FOUND, status_code=404)  # noqa: E701
        drop_ids = [i for i in ids if i != keep_id]
        with self._lock, self._conn:
            for did in drop_ids:
                self._conn.execute("UPDATE edges SET source_node_id = ? WHERE tenant_id = ? AND source_node_id = ?", (keep_id, tid, did))
                self._conn.execute("UPDATE edges SET target_node_id = ? WHERE tenant_id = ? AND target_node_id = ?", (keep_id, tid, did))
                self._conn.execute("DELETE FROM nodes WHERE tenant_id = ? AND node_id = ?", (tid, did))
            self._conn.execute("DELETE FROM edges WHERE tenant_id = ? AND source_node_id = target_node_id", (tid,))
            self._conn.execute("DELETE FROM edges WHERE tenant_id = ? AND rowid NOT IN (SELECT MIN(rowid) FROM edges WHERE tenant_id = ? GROUP BY source_node_id, target_node_id, relation)", (tid, tid))
        return {"kept_node_id": keep_id, "merged_node_ids": drop_ids}

    def preview_prune_subgraph(self, tenant_id: str, node_id: str, *, max_depth: int = s.MAX_DEPTH, max_nodes: int = s.MAX_NODES) -> dict[str, Any]:
        tid, nid = h.norm_tenant(tenant_id), node_id.strip()
        if self.get_node(tid, nid) is None: raise s.SecondBrainError(f"Node '{nid}' not found.", code=s.BRAIN_NOT_FOUND, status_code=404)  # noqa: E701
        out_adj, visited, queue, truncated = {}, {nid}, deque([(nid, 0)]), False
        for e in self.list_edges(tid, limit_edges=h.QUERY_LIMIT): out_adj.setdefault(e.source_node_id, []).append(e.target_node_id)  # noqa: E701
        while queue:
            cur, d = queue.popleft()
            if d >= max_depth: continue  # noqa: E701
            for nxt in out_adj.get(cur, ()):
                if nxt in visited: continue  # noqa: E701
                if len(visited) >= max_nodes: truncated = True; continue  # noqa: E701,E702
                visited.add(nxt); queue.append((nxt, d + 1))  # noqa: E702
        nids, ph = sorted(visited), ",".join("?" for _ in visited)
        with self._lock:
            eids = sorted(r["edge_id"] for r in self._conn.execute(f"SELECT edge_id FROM edges WHERE tenant_id = ? AND (source_node_id IN ({ph}) OR target_node_id IN ({ph}))", (tid, *nids, *nids)).fetchall())
        return {"node_id": nid, "affected_node_ids": nids, "affected_edge_ids": eids, "affected_nodes_count": len(nids), "affected_edges_count": len(eids), "truncated": truncated}

    def prune_subgraph(self, tenant_id: str, node_id: str) -> dict[str, Any]:
        tid, prev = h.norm_tenant(tenant_id), self.preview_prune_subgraph(tenant_id, node_id)
        nids, ph = prev["affected_node_ids"], ",".join("?" for _ in prev["affected_node_ids"])
        with self._lock, self._conn:
            cur_e = self._conn.execute(f"DELETE FROM edges WHERE tenant_id = ? AND (source_node_id IN ({ph}) OR target_node_id IN ({ph}))", (tid, *nids, *nids))
            cur_n = self._conn.execute(f"DELETE FROM nodes WHERE tenant_id = ? AND node_id IN ({ph})", (tid, *nids))
        return {"pruned_node_id": prev["node_id"], "deleted_nodes": cur_n.rowcount, "deleted_edges": cur_e.rowcount, "affected_node_ids": nids, "affected_edge_ids": prev["affected_edge_ids"]}

    def reset(self) -> None:
        with self._lock, self._conn: self._conn.execute("DELETE FROM edges"); self._conn.execute("DELETE FROM nodes")  # noqa: E701,E702


__all__ = ["BrainGraphStore"]
