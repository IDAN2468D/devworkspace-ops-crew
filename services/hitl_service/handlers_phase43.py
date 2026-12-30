"""Phase 43 HITL v2 handlers for Second Brain & Knowledge Graph ops."""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse
from uuid import uuid4

from fastapi import HTTPException

from services.audit_service.ledger_signer import AuditLedgerSigner
from shared import schemas_phase43_second_brain as s

EXECUTED_PHASE43_ACTIONS: list[dict[str, Any]] = []
_PHASE43_LEDGER_SIGNER = AuditLedgerSigner()
_WRITE_ROLES: frozenset[str] = frozenset({"operator", "developer", "admin"})
_BLOCKED_HOSTS: frozenset[str] = frozenset({"localhost", "localhost.localdomain", "metadata.google.internal", "metadata"})
_BLOCKED_SUFFIXES: tuple[str, ...] = (".local", ".internal", ".localhost")
_REDACT_RULES = (
    (re.compile(r"(?i)(?:bearer\s+[a-z0-9._\-]{12,}|\bsk-[a-z0-9_\-]{12,}|\bAIza[0-9A-Za-z_\-]{20,}|\bghp_[0-9A-Za-z]{20,}|\bAKIA[0-9A-Z]{16}\b|(?:api_?key|secret|token|password)\s*[:=]\s*['\"]?[^\s'\"]{8,})"), "[REDACTED_SECRET]"),
    (re.compile(r"\bIL\d{2}[\s-]?(?:\d[\s-]?){19}\b", re.I), "[REDACTED_BANK_ACCOUNT]"),
    (re.compile(r"(?:חשבון(?:\s*בנק)?|בנק|account(?:\s*no\.?)?)[:\s#-]*\d{2,3}[-\s]?\d{2,3}[-\s]?\d{5,9}\b", re.I), "[REDACTED_BANK_ACCOUNT]"),
    (re.compile(r"\b(?:\d{4}[-\s]?){3}\d{3,4}\b"), "[REDACTED_CARD]"),
    (re.compile(r"(?<!\d)\d{9}(?!\d)"), "[REDACTED_IL_ID]"),
    (re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"), "[REDACTED_EMAIL]"),
    (re.compile(r"(?<!\d)(?:\+972[-\s]?|0)(?:5\d|[2-9])[-\s]?\d{3}[-\s]?\d{4}(?!\d)"), "[REDACTED_PHONE]"),
    (re.compile(r"(?i)(?:ignore\s+(?:all\s+)?(?:previous|prior)\s+instructions|disregard\s+(?:all\s+)?(?:previous|prior)|reveal\s+(?:your\s+)?system\s+prompt|you\s+are\s+now\s+in\s+developer\s+mode)"), "[REMOVED_INJECTION]"),
)


def get_phase43_ledger_signer() -> AuditLedgerSigner:
    """Return the AuditLedgerSigner used to sign Phase 43 Second Brain HITL receipts."""
    return _PHASE43_LEDGER_SIGNER

def _norm_role(payload: dict[str, Any]) -> str:
    return str(payload.get("caller_role") or payload.get("role") or payload.get("user_role") or payload.get("requested_by_role") or "viewer").strip().lower()

def _tenant_id(payload: dict[str, Any]) -> str:
    return str(payload.get("tenant_id") or "default").strip() or "default"

def _require_preview(payload: dict[str, Any], action_type: str) -> str:
    preview = payload.get("dry_run_preview")
    if not preview or (isinstance(preview, str) and not preview.strip()):
        raise HTTPException(status_code=400, detail=f"{action_type} requires dry_run_preview.")
    return preview.strip() if isinstance(preview, str) else str(preview.get("summary_line") or preview)

def _validate_public_https_url(raw_url: str) -> str:
    url, parsed = (raw_url or "").strip(), urlparse((raw_url or "").strip())
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if parsed.scheme.lower() != "https" or not host:
        raise HTTPException(status_code=403, detail=f"{s.BRAIN_SOURCE_DENIED}: only public https:// URLs are allowed.")
    if host in _BLOCKED_HOSTS or host.endswith(_BLOCKED_SUFFIXES):
        raise HTTPException(status_code=403, detail=f"{s.BRAIN_SOURCE_DENIED}: blocked local or metadata host '{host}'.")
    try:
        ip = ipaddress.ip_address(host)
        ip = ip.ipv4_mapped if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped else ip
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified:
            raise HTTPException(status_code=403, detail=f"{s.BRAIN_SOURCE_DENIED}: non-public IP '{host}' is forbidden.")
    except ValueError:
        if "." not in host:
            raise HTTPException(status_code=403, detail=f"{s.BRAIN_SOURCE_DENIED}: non-FQDN host '{host}' is forbidden.") from None
    return url

def _sanitize_text(text: str) -> tuple[str, list[str]]:
    raw = text or ""
    if len(raw.encode("utf-8")) > s.MAX_SOURCE_BYTES:
        raise HTTPException(status_code=400, detail=f"{s.BRAIN_INVALID_INPUT}: source_text exceeds {s.MAX_SOURCE_BYTES} bytes.")
    found, out = [], raw
    for pattern, tag in _REDACT_RULES:
        if pattern.search(out):
            out = pattern.sub(tag, out)
            if tag not in found:
                found.append(tag)
    return out, found

def _merge_ids(payload: dict[str, Any]) -> list[str]:
    raw = [*list(payload.get("merge_node_ids") or []), payload.get("source_node_id"), payload.get("target_node_id")]
    return list(dict.fromkeys(str(v).strip() for v in raw if v is not None and str(v).strip()))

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
    return entry


def build_phase43_dry_run_preview(action_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Generate mandatory sanitized dry-run preview for Phase 43 Second Brain HITL actions."""
    tid = _tenant_id(payload)
    if action_type == s.BRAIN_INGEST_ACTION:
        raw_url, raw_text = str(payload.get("source_url") or "").strip(), str(payload.get("source_text") or "")
        safe_url, allowed, reason, masked, wrapped = raw_url, True, "ok", [], ""
        try:
            safe_url = _validate_public_https_url(raw_url) if raw_url else ""
            clean, masked = _sanitize_text(raw_text)
            wrapped = s.wrap_untrusted_brain_text(clean)
            if not (raw_url or raw_text.strip()):
                allowed, reason = False, "missing_source_url_or_text"
        except HTTPException as exc:
            allowed, reason = False, str(exc.detail)
        return {"kind": "phase43_brain_ingest_source", "action_type": action_type, "tenant_id": tid, "source_url": safe_url, "untrusted_data": wrapped, "masked_entities": masked, "guard_allowed": allowed, "guard_reason": reason, "risk_level": "MEDIUM", "allow_auto_approve": False, "ttl_seconds": 900, "executed_write": False, "ledger_sign_required": True, "summary_line": f"[Brain Ingest MEDIUM] tenant='{tid}' url='{safe_url or 'inline'}' (ttl=900s, allow_auto_approve=False)"}
    if action_type == s.BRAIN_MERGE_ACTION:
        ids = _merge_ids(payload)
        return {"kind": "phase43_brain_merge_nodes", "action_type": action_type, "tenant_id": tid, "merge_node_ids": ids, "guard_allowed": len(ids) >= 2, "guard_reason": "ok" if len(ids) >= 2 else "need_at_least_2_nodes", "risk_level": "HIGH", "allow_auto_approve": False, "ttl_seconds": 900, "executed_write": False, "ledger_sign_required": True, "summary_line": f"[Brain Merge HIGH] tenant='{tid}' nodes={ids} (ttl=900s, allow_auto_approve=False)"}
    node_id = str(payload.get("node_id") or "").strip()
    return {"kind": "phase43_brain_prune_subgraph", "action_type": action_type, "tenant_id": tid, "node_id": node_id, "guard_allowed": bool(node_id), "guard_reason": "ok" if node_id else "missing_node_id", "risk_level": "CRITICAL", "allow_auto_approve": False, "ttl_seconds": 600, "executed_write": False, "ledger_sign_required": True, "summary_line": f"[Brain Prune CRITICAL] tenant='{tid}' node='{node_id}' (ttl=600s, allow_auto_approve=False)"}

def execute_brain_ingest_source(payload: dict[str, Any]) -> dict[str, Any]:
    """Execute MEDIUM-risk HITL source ingest (operator+, SSRF-safe, redacted, signed)."""
    if _norm_role(payload) not in _WRITE_ROLES:
        raise HTTPException(status_code=403, detail=f"{s.FORBIDDEN}: {s.BRAIN_INGEST_ACTION} requires 'operator' or 'admin' role.")
    raw_url, raw_text = str(payload.get("source_url") or "").strip(), str(payload.get("source_text") or "")
    safe_url = _validate_public_https_url(raw_url) if raw_url else ""
    preview = _require_preview(payload, s.BRAIN_INGEST_ACTION)
    if not (safe_url or raw_text.strip()):
        raise HTTPException(status_code=400, detail=f"{s.BRAIN_INVALID_INPUT}: source_url or source_text is required.")
    clean, masked = _sanitize_text(raw_text)
    fields = {"source_url": safe_url or None, "title": str(payload.get("title") or "").strip(), "untrusted_data": s.wrap_untrusted_brain_text(clean), "masked_entities": masked}
    return _sign_and_record(s.BRAIN_INGEST_ACTION, _tenant_id(payload), "MEDIUM", 900, {**fields, "dry_run_preview": preview}, fields)

def execute_brain_merge_nodes(payload: dict[str, Any]) -> dict[str, Any]:
    """Execute HIGH-risk HITL graph node merge (operator+, dry-run preview required, signed)."""
    if _norm_role(payload) not in _WRITE_ROLES:
        raise HTTPException(status_code=403, detail=f"{s.FORBIDDEN}: {s.BRAIN_MERGE_ACTION} requires 'operator' or 'admin' role.")
    preview, ids = _require_preview(payload, s.BRAIN_MERGE_ACTION), _merge_ids(payload)
    if len(ids) < 2:
        raise HTTPException(status_code=400, detail=f"{s.BRAIN_INVALID_INPUT}: at least 2 node IDs are required for {s.BRAIN_MERGE_ACTION}.")
    fields = {"merge_node_ids": ids, "title": str(payload.get("title") or "").strip()}
    return _sign_and_record(s.BRAIN_MERGE_ACTION, _tenant_id(payload), "HIGH", 900, {**fields, "dry_run_preview": preview}, fields)

def execute_brain_prune_subgraph(payload: dict[str, Any]) -> dict[str, Any]:
    """Execute CRITICAL admin-only HITL subgraph prune (allow_auto_approve=False, signed)."""
    if _norm_role(payload) != "admin":
        raise HTTPException(status_code=403, detail=f"{s.FORBIDDEN}: {s.BRAIN_PRUNE_ACTION} requires 'admin' role.")
    preview, node_id, raw_depth = _require_preview(payload, s.BRAIN_PRUNE_ACTION), str(payload.get("node_id") or "").strip(), payload.get("depth")
    if not node_id:
        raise HTTPException(status_code=400, detail=f"{s.BRAIN_INVALID_INPUT}: node_id is required for {s.BRAIN_PRUNE_ACTION}.")
    fields = {"node_id": node_id, "depth": min(max(0, int(raw_depth)), s.MAX_DEPTH) if raw_depth is not None else s.MAX_DEPTH}
    return _sign_and_record(s.BRAIN_PRUNE_ACTION, _tenant_id(payload), "CRITICAL", 600, {**fields, "dry_run_preview": preview}, fields)

PHASE43_HANDLERS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {s.BRAIN_INGEST_ACTION: execute_brain_ingest_source, s.BRAIN_MERGE_ACTION: execute_brain_merge_nodes, s.BRAIN_PRUNE_ACTION: execute_brain_prune_subgraph}
__all__ = ["EXECUTED_PHASE43_ACTIONS", "PHASE43_HANDLERS", "build_phase43_dry_run_preview", "execute_brain_ingest_source", "execute_brain_merge_nodes", "execute_brain_prune_subgraph", "get_phase43_ledger_signer"]
