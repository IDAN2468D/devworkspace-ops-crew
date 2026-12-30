"""Phase 43 MCP Tool #89: second_brain_graph_ops (local SQLite, SSRF guard, HITL v2)."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from services.audit_service.ledger_signer import AuditLedgerSigner
from services.mcp_server_service.brain_graph_store import BrainGraphStore
from services.mcp_server_service.brain_ingest_guard import guard_brain_source, redact_brain_text
from shared.schemas_phase43_second_brain import (
    BRAIN_DEPTH_EXCEEDED,
    BRAIN_INGEST_ACTION,
    BRAIN_INVALID_INPUT,
    BRAIN_MERGE_ACTION,
    BRAIN_PRUNE_ACTION,
    BRAIN_READ_ACTIONS,
    BRAIN_WRITE_ACTIONS,
    FORBIDDEN,
    MAX_DEPTH,
    MAX_NODES,
    SecondBrainError,
    SecondBrainResult,
)

BRAIN_ALLOWED_ACTIONS: frozenset[str] = BRAIN_READ_ACTIONS | BRAIN_WRITE_ACTIONS
BRAIN_WRITE_ROLES: frozenset[str] = frozenset({"operator", "developer", "admin"})
BRAIN_ADMIN_ROLES: frozenset[str] = frozenset({"admin"})
PHASE43_STRICT_TENANT_TOOLS: frozenset[str] = frozenset({"second_brain_graph_ops"})
BRAIN_HITL_PROPOSALS: list[dict[str, Any]] = []

_DEFAULT_STORE = BrainGraphStore()
_BRAIN_LEDGER_SIGNER = AuditLedgerSigner()


def _norm_tenant(tenant_id: str | None) -> str: return (tenant_id or "default").strip() or "default"
def get_brain_store() -> BrainGraphStore: return _DEFAULT_STORE
def get_brain_ledger_signer() -> AuditLedgerSigner: return _BRAIN_LEDGER_SIGNER
def reset_brain_store() -> None:
    _DEFAULT_STORE.reset()
    BRAIN_HITL_PROPOSALS.clear()


def _err(status_code: int, code: str, message: str, *, action: str, tenant_id: str) -> dict[str, Any]:
    return SecondBrainResult(
        ok=False, action=action, tenant_id=tenant_id, status_code=status_code,
        error_code=code, message=message, executed_write=False,
    ).model_dump(mode="json")


def _handle_read(
    act: str, tid: str, query: str, source_node_id: str, target_node_id: str,
    depth: int, limit_nodes: int, days: int, store: BrainGraphStore,
) -> dict[str, Any]:
    if act == "query":
        nodes = store.query_nodes(tid, query, limit_nodes=min(max(1, int(limit_nodes)), MAX_NODES))
        return SecondBrainResult(ok=True, action=act, tenant_id=tid, nodes=nodes, data={"count": len(nodes)}).model_dump(mode="json")
    if act == "path":
        if depth > MAX_DEPTH:
            raise SecondBrainError(f"{BRAIN_DEPTH_EXCEEDED}: depth {depth} exceeds MAX_DEPTH={MAX_DEPTH}.", code=BRAIN_DEPTH_EXCEEDED, status_code=400)
        if not source_node_id or not target_node_id:
            raise SecondBrainError("source_node_id and target_node_id are required.", code=BRAIN_INVALID_INPUT, status_code=400)
        path_res = store.find_path(tid, source_node_id, target_node_id, depth=depth, max_nodes=min(max(1, int(limit_nodes)), MAX_NODES))
        return SecondBrainResult(ok=True, action=act, tenant_id=tid, path=path_res, nodes=path_res.nodes, edges=path_res.edges).model_dump(mode="json")
    if act == "contradictions":
        items = store.find_contradictions(tid)
        return SecondBrainResult(ok=True, action=act, tenant_id=tid, contradictions=items, data={"count": len(items)}).model_dump(mode="json")
    digest = store.weekly_digest(tid, days=days)
    return SecondBrainResult(ok=True, action="digest", tenant_id=tid, digest=digest, contradictions=digest["open_contradictions"]).model_dump(mode="json")


def _handle_write_proposal(
    act: str, tid: str, role: str, source_url: str | None, source_text: str, title: str,
    node_id: str, merge_node_ids: list[str], target_node_id: str,
) -> dict[str, Any]:
    if act == "ingest":
        if role not in BRAIN_WRITE_ROLES:
            return _err(403, FORBIDDEN, "ingest requires operator, developer, or admin role.", action=act, tenant_id=tid)
        guarded = guard_brain_source(source_text, source_url)
        safe_title, title_masked = redact_brain_text(title)
        masked = list(dict.fromkeys([*guarded["masked_entities"], *title_masked]))
        hitl_action, risk, ttl, ref_id = BRAIN_INGEST_ACTION, "MEDIUM", 900, f"bingest_{uuid4().hex[:10]}"
        untrusted = guarded["untrusted_data"]
        preview = {
            "summary": f"Ingest brain source '{safe_title or guarded['source_url'] or 'note'}' for tenant '{tid}'",
            "tenant_id": tid, "title": safe_title, "source_url": guarded["source_url"],
            "byte_length": guarded["byte_length"], "masked_entities": masked,
        }
    elif act == "merge":
        if role not in BRAIN_WRITE_ROLES:
            return _err(403, FORBIDDEN, "merge requires operator, developer, or admin role.", action=act, tenant_id=tid)
        clean_ids = list(dict.fromkeys(i.strip() for i in merge_node_ids if i and i.strip()))
        if len(clean_ids) < 2:
            return _err(400, BRAIN_INVALID_INPUT, "merge requires at least 2 merge_node_ids.", action=act, tenant_id=tid)
        hitl_action, risk, ttl, ref_id = BRAIN_MERGE_ACTION, "HIGH", 900, f"bmerge_{uuid4().hex[:10]}"
        untrusted, masked = None, []
        preview = {
            "summary": f"Merge nodes {clean_ids} for tenant '{tid}'",
            "tenant_id": tid, "merge_node_ids": clean_ids, "target_node_id": target_node_id or clean_ids[0],
        }
    else:
        if role not in BRAIN_ADMIN_ROLES:
            return _err(403, FORBIDDEN, "prune requires admin role.", action=act, tenant_id=tid)
        if not node_id:
            return _err(400, BRAIN_INVALID_INPUT, "prune requires node_id.", action=act, tenant_id=tid)
        hitl_action, risk, ttl, ref_id = BRAIN_PRUNE_ACTION, "CRITICAL", 600, f"bprune_{uuid4().hex[:10]}"
        untrusted, masked = None, []
        preview = {
            "summary": f"Prune subgraph rooted at '{node_id}' for tenant '{tid}' (CRITICAL)",
            "tenant_id": tid, "node_id": node_id,
        }
    receipt = _BRAIN_LEDGER_SIGNER.append_receipt(
        tid, ref_id,
        {
            "action_id": ref_id, "action_type": hitl_action, "risk_level": risk,
            "ttl_seconds": ttl, "allow_auto_approve": False, "tenant_id": tid,
            "role": role, "dry_run_preview": preview,
        },
    )
    res = SecondBrainResult(
        ok=True, action=act, tenant_id=tid, status_code=200, executed_write=False,
        risk_level=risk, allow_auto_approve=False, ttl_seconds=ttl,
        hitl_action_type=hitl_action, untrusted_data=untrusted, masked_entities=masked,
        dry_run_preview=preview, ledger_receipt=receipt.model_dump(mode="json"), message="pending_hitl",
    ).model_dump(mode="json")
    BRAIN_HITL_PROPOSALS.append(res)
    return res


def second_brain_graph_ops(
    action: str = "query",
    query: str = "",
    source_url: str | None = None,
    source_text: str = "",
    title: str = "",
    node_id: str = "",
    source_node_id: str = "",
    target_node_id: str = "",
    merge_node_ids: list[str] | None = None,
    relation: str = "related_to",
    depth: int = 2,
    limit_nodes: int = 20,
    days: int = 7,
    tenant_id: str = "default",
    caller_role: str = "viewer",
    *,
    store: BrainGraphStore | None = None,
) -> dict[str, Any]:
    """MCP Tool #89: Free local SQLite Second Brain & Knowledge Graph ops (SSRF-safe, HITL v2)."""
    del relation  # accepted for unified schema parity across graph actions
    act, tid, role = (action or "").strip().lower(), _norm_tenant(tenant_id), (caller_role or "viewer").strip().lower()
    if act not in BRAIN_ALLOWED_ACTIONS:
        return _err(400, BRAIN_INVALID_INPUT, f"Unsupported action '{act}'.", action=act, tenant_id=tid)
    try:
        if act in BRAIN_READ_ACTIONS:
            return _handle_read(
                act, tid, query, source_node_id.strip(), target_node_id.strip(),
                int(depth), int(limit_nodes), int(days), store or _DEFAULT_STORE,
            )
        return _handle_write_proposal(
            act, tid, role, source_url, source_text, title,
            node_id.strip(), merge_node_ids or [], target_node_id.strip(),
        )
    except SecondBrainError as exc:
        return _err(exc.status_code, exc.code, str(exc), action=act, tenant_id=tid)


__all__ = [
    "BRAIN_ADMIN_ROLES",
    "BRAIN_ALLOWED_ACTIONS",
    "BRAIN_HITL_PROPOSALS",
    "BRAIN_WRITE_ROLES",
    "PHASE43_STRICT_TENANT_TOOLS",
    "get_brain_ledger_signer",
    "get_brain_store",
    "reset_brain_store",
    "second_brain_graph_ops",
]
