"""Phase 43 HITL v2 handlers for Second Brain & Knowledge Graph ops."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from fastapi import HTTPException

from services.audit_service.ledger_signer import AuditLedgerSigner
from shared import schemas_phase43_second_brain as s
from shared.brain_guard import (
    parse_strict_depth,
    sanitize_and_redact_brain_text,
    validate_brain_source_url,
    wrap_untrusted_brain_text,
)

EXECUTED_PHASE43_ACTIONS: list[dict[str, Any]] = []
MAX_EXECUTED_PHASE43_ACTIONS = 1000
_PHASE43_LEDGER_SIGNER = AuditLedgerSigner()
_WRITE_ROLES: frozenset[str] = frozenset({"operator", "developer", "admin"})


def get_phase43_ledger_signer() -> AuditLedgerSigner:
    """Return the AuditLedgerSigner used to sign Phase 43 Second Brain HITL receipts."""
    return _PHASE43_LEDGER_SIGNER


def _norm_role(payload: dict[str, Any]) -> str:
    return str(payload.get("_auth_role") or payload.get("caller_role") or payload.get("role") or payload.get("user_role") or payload.get("requested_by_role") or "viewer").strip().lower()


def _tenant_id(payload: dict[str, Any]) -> str:
    return str(payload.get("tenant_id") or "default").strip() or "default"


def _redact_field(value: Any, masked: list[str]) -> str:
    clean, found = sanitize_and_redact_brain_text(str(value or "").strip())
    for tag in found:
        if tag not in masked:
            masked.append(tag)
    return clean


def _redact_list(raw: Any, masked: list[str], *, limit: int = s.MAX_NODES) -> list[str]:
    if not isinstance(raw, (list, tuple)):
        return []
    deduped = list(dict.fromkeys(str(v).strip() for v in raw if v is not None and str(v).strip()))[:limit]
    return [_redact_field(v, masked) for v in deduped]


def _check_source_bytes(raw: str) -> None:
    if len(raw.encode("utf-8")) > s.MAX_SOURCE_BYTES:
        raise HTTPException(status_code=413, detail=f"{s.BRAIN_INVALID_INPUT}: source_text exceeds {s.MAX_SOURCE_BYTES} bytes.")


def _validate_url(raw_url: str) -> str:
    try:
        return validate_brain_source_url(raw_url)
    except ValueError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


def _parse_depth(raw_depth: Any) -> int:
    if raw_depth is None:
        return s.MAX_DEPTH
    try:
        return parse_strict_depth(raw_depth, max_depth=s.MAX_DEPTH)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _require_preview(payload: dict[str, Any], action_type: str, masked: list[str]) -> str:
    preview = payload.get("dry_run_preview")
    if not preview or (isinstance(preview, str) and not preview.strip()):
        raise HTTPException(status_code=400, detail=f"{action_type} requires dry_run_preview.")
    raw = preview.strip() if isinstance(preview, str) else str(preview.get("summary_line") or preview)
    return _redact_field(raw, masked)


def _merge_ids(payload: dict[str, Any], masked: list[str]) -> list[str]:
    raw = [*list(payload.get("merge_node_ids") or []), payload.get("source_node_id"), payload.get("target_node_id")]
    return _redact_list(raw, masked)


def _safe_count(value: Any, fallback: int) -> int:
    if isinstance(value, bool) or value is None:
        return fallback
    try:
        n = int(value)
        return n if n >= 0 and str(n) == str(value).strip() else fallback
    except (TypeError, ValueError):
        return fallback


def _prune_impact(payload: dict[str, Any], masked: list[str]) -> dict[str, Any]:
    prev = payload.get("dry_run_preview") if isinstance(payload.get("dry_run_preview"), dict) else {}
    src = lambda k: payload[k] if k in payload else prev.get(k)  # noqa: E731
    node_ids, edge_ids = _redact_list(src("affected_node_ids"), masked), _redact_list(src("affected_edge_ids"), masked, limit=s.MAX_NODES * 4)
    return {
        "affected_node_ids": node_ids, "affected_edge_ids": edge_ids,
        "affected_nodes_count": _safe_count(src("affected_nodes_count"), len(node_ids)),
        "affected_edges_count": _safe_count(src("affected_edges_count"), len(edge_ids)),
    }


def _sign_and_record(action_type: str, tid: str, risk: str, ttl: int, receipt_fields: dict[str, Any], extra: dict[str, Any]) -> dict[str, Any]:
    ref_id = f"p43_{uuid4().hex[:10]}"
    receipt = _PHASE43_LEDGER_SIGNER.append_receipt(tid, ref_id, {"action_id": ref_id, "action_type": action_type, "risk_level": risk, "tenant_id": tid, **receipt_fields})
    entry: dict[str, Any] = {
        "mode": "dry_run", "action_type": action_type, "execution_ref": ref_id, "tenant_id": tid, **extra,
        "risk_level": risk, "allow_auto_approve": False, "ttl_seconds": ttl, "executed_write": False,
        "ledger_sign_required": True, "ledger_signature": receipt.jws_signature,
        "ledger_receipt": receipt.model_dump(mode="json"), "executed_at": datetime.now(UTC).isoformat(),
    }
    EXECUTED_PHASE43_ACTIONS.append(entry)
    if len(EXECUTED_PHASE43_ACTIONS) > MAX_EXECUTED_PHASE43_ACTIONS:
        del EXECUTED_PHASE43_ACTIONS[:-MAX_EXECUTED_PHASE43_ACTIONS]
    return entry


def build_phase43_dry_run_preview(action_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Generate mandatory sanitized dry-run preview for Phase 43 Second Brain HITL actions."""
    tid, masked = _tenant_id(payload), []
    safe_title = _redact_field(payload.get("title"), masked)
    if action_type == s.BRAIN_INGEST_ACTION:
        raw_url = str(payload.get("source_url") or "").strip()
        raw_text = str(payload.get("source_text") or payload.get("notes") or payload.get("content") or "")
        safe_url, allowed, reason, wrapped = "", True, "ok", ""
        try:
            safe_url = _redact_field(_validate_url(raw_url), masked) if raw_url else ""
            _check_source_bytes(raw_text)
            wrapped = wrap_untrusted_brain_text(_redact_field(raw_text, masked))
            if not (raw_url or raw_text.strip()):
                allowed, reason = False, "missing_source_url_or_text"
        except HTTPException as exc:
            allowed, reason = False, str(exc.detail)
        return {"kind": "phase43_brain_ingest_source", "action_type": action_type, "tenant_id": tid, "title": safe_title, "source_url": safe_url, "untrusted_data": wrapped, "masked_entities": masked, "guard_allowed": allowed, "guard_reason": reason, "risk_level": "MEDIUM", "allow_auto_approve": False, "ttl_seconds": 900, "executed_write": False, "ledger_sign_required": True, "summary_line": f"[Brain Ingest MEDIUM] tenant='{tid}' url='{safe_url or 'inline'}' (ttl=900s, allow_auto_approve=False)"}
    if action_type == s.BRAIN_MERGE_ACTION:
        ids = _merge_ids(payload, masked)
        safe_target = _redact_field(payload.get("target_node_id"), masked) if payload.get("target_node_id") else None
        return {"kind": "phase43_brain_merge_nodes", "action_type": action_type, "tenant_id": tid, "title": safe_title, "merge_node_ids": ids, "target_node_id": safe_target, "masked_entities": masked, "guard_allowed": len(ids) >= 2, "guard_reason": "ok" if len(ids) >= 2 else "need_at_least_2_nodes", "risk_level": "HIGH", "allow_auto_approve": False, "ttl_seconds": 900, "executed_write": False, "ledger_sign_required": True, "summary_line": f"[Brain Merge HIGH] tenant='{tid}' nodes={ids} (ttl=900s, allow_auto_approve=False)"}
    node_id = _redact_field(payload.get("node_id"), masked)
    impact, allowed, reason, depth = _prune_impact(payload, masked), bool(node_id), "ok" if node_id else "missing_node_id", s.MAX_DEPTH
    try:
        depth = _parse_depth(payload.get("depth"))
    except HTTPException as exc:
        allowed, reason = False, str(exc.detail)
    return {"kind": "phase43_brain_prune_subgraph", "action_type": action_type, "tenant_id": tid, "title": safe_title, "node_id": node_id, "depth": depth, **impact, "masked_entities": masked, "guard_allowed": allowed, "guard_reason": reason, "risk_level": "CRITICAL", "allow_auto_approve": False, "ttl_seconds": 600, "executed_write": False, "ledger_sign_required": True, "summary_line": f"[Brain Prune CRITICAL] tenant='{tid}' node='{node_id}' depth={depth} nodes={impact['affected_nodes_count']} edges={impact['affected_edges_count']} (ttl=600s, allow_auto_approve=False)"}


def execute_brain_ingest_source(payload: dict[str, Any]) -> dict[str, Any]:
    """Execute MEDIUM-risk HITL source ingest (operator+, SSRF-safe, redacted, signed)."""
    if _norm_role(payload) not in _WRITE_ROLES:
        raise HTTPException(status_code=403, detail=f"{s.FORBIDDEN}: {s.BRAIN_INGEST_ACTION} requires 'operator' or 'admin' role.")
    raw_url = str(payload.get("source_url") or "").strip()
    raw_text = str(payload.get("source_text") or payload.get("notes") or payload.get("content") or "")
    validated_url, masked = _validate_url(raw_url) if raw_url else "", []
    preview = _require_preview(payload, s.BRAIN_INGEST_ACTION, masked)
    if not (validated_url or raw_text.strip()):
        raise HTTPException(status_code=400, detail=f"{s.BRAIN_INVALID_INPUT}: source_url or source_text is required.")
    _check_source_bytes(raw_text)
    fields = {"source_url": _redact_field(validated_url, masked) if validated_url else None, "title": _redact_field(payload.get("title"), masked), "untrusted_data": wrap_untrusted_brain_text(_redact_field(raw_text, masked)), "masked_entities": masked}
    return _sign_and_record(s.BRAIN_INGEST_ACTION, _tenant_id(payload), "MEDIUM", 900, {**fields, "dry_run_preview": preview}, fields)


def execute_brain_merge_nodes(payload: dict[str, Any]) -> dict[str, Any]:
    """Execute HIGH-risk HITL graph node merge (operator+, dry-run preview required, signed)."""
    if _norm_role(payload) not in _WRITE_ROLES:
        raise HTTPException(status_code=403, detail=f"{s.FORBIDDEN}: {s.BRAIN_MERGE_ACTION} requires 'operator' or 'admin' role.")
    masked: list[str] = []
    preview, ids = _require_preview(payload, s.BRAIN_MERGE_ACTION, masked), _merge_ids(payload, masked)
    if len(ids) < 2:
        raise HTTPException(status_code=400, detail=f"{s.BRAIN_INVALID_INPUT}: at least 2 node IDs are required for {s.BRAIN_MERGE_ACTION}.")
    safe_target = _redact_field(payload.get("target_node_id"), masked) if payload.get("target_node_id") else None
    fields = {"merge_node_ids": ids, "target_node_id": safe_target, "title": _redact_field(payload.get("title"), masked), "masked_entities": masked}
    return _sign_and_record(s.BRAIN_MERGE_ACTION, _tenant_id(payload), "HIGH", 900, {**fields, "dry_run_preview": preview}, fields)


def execute_brain_prune_subgraph(payload: dict[str, Any]) -> dict[str, Any]:
    """Execute CRITICAL admin-only HITL subgraph prune (allow_auto_approve=False, signed)."""
    if _norm_role(payload) != "admin":
        raise HTTPException(status_code=403, detail=f"{s.FORBIDDEN}: {s.BRAIN_PRUNE_ACTION} requires 'admin' role.")
    masked: list[str] = []
    preview, node_id = _require_preview(payload, s.BRAIN_PRUNE_ACTION, masked), _redact_field(payload.get("node_id"), masked)
    if not node_id:
        raise HTTPException(status_code=400, detail=f"{s.BRAIN_INVALID_INPUT}: node_id is required for {s.BRAIN_PRUNE_ACTION}.")
    depth, impact = _parse_depth(payload.get("depth")), _prune_impact(payload, masked)
    fields = {"node_id": node_id, "depth": depth, "title": _redact_field(payload.get("title"), masked), **impact, "masked_entities": masked}
    return _sign_and_record(s.BRAIN_PRUNE_ACTION, _tenant_id(payload), "CRITICAL", 600, {**fields, "dry_run_preview": preview}, fields)


PHASE43_HANDLERS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {s.BRAIN_INGEST_ACTION: execute_brain_ingest_source, s.BRAIN_MERGE_ACTION: execute_brain_merge_nodes, s.BRAIN_PRUNE_ACTION: execute_brain_prune_subgraph}
__all__ = ["EXECUTED_PHASE43_ACTIONS", "MAX_EXECUTED_PHASE43_ACTIONS", "PHASE43_HANDLERS", "build_phase43_dry_run_preview", "execute_brain_ingest_source", "execute_brain_merge_nodes", "execute_brain_prune_subgraph", "get_phase43_ledger_signer"]
