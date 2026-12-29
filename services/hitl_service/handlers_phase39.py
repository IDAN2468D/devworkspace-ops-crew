"""Phase 39 HITL v2 handlers for k8s_rollout_restart (HIGH) and k8s_scale_deployment (CRITICAL)."""

from __future__ import annotations

import logging
import shutil
import subprocess
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from fastapi import HTTPException

from services.audit_service.ledger_signer import AuditLedgerSigner
from services.mcp_server_service.k8s_cluster_client import (
    is_k8s_live_enabled,
    redact_k8s_text,
    validate_k8s_guardrails,
)
from shared import schemas_phase39_k8s as s

logger = logging.getLogger(__name__)
EXECUTED_PHASE39_ACTIONS: list[dict[str, Any]] = []
_PHASE39_LEDGER_SIGNER = AuditLedgerSigner()
_RESTART_ROLES: frozenset[str] = frozenset({"operator", "developer", "admin"})
_RESTART_TTL_SECONDS = 900


def get_phase39_ledger_signer() -> AuditLedgerSigner:
    """Return the AuditLedgerSigner used to sign Phase 39 K8s HITL receipts."""
    return _PHASE39_LEDGER_SIGNER


def _norm_role(payload: dict[str, Any]) -> str:
    return str(payload.get("role") or payload.get("user_role") or payload.get("requested_by_role") or "viewer").strip().lower()


def _validate_target(ns: str, dep: str, *, replicas: int | None = None) -> tuple[str, str]:
    clean_dep = (dep or "").strip()
    if not clean_dep:
        raise HTTPException(status_code=400, detail="deployment_name is required.")
    if replicas is not None and isinstance(replicas, bool):
        raise HTTPException(status_code=400, detail=f"{s.ERROR_SCALE_OUT_OF_BOUNDS}: replicas must be int in [{s.SCALE_MIN}, {s.SCALE_MAX}].")
    try:
        safe_ns, _res, _v = validate_k8s_guardrails(ns, resource="deployments", verb="get", deployment_name=clean_dep, replicas=replicas)
    except s.K8sOpsError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return safe_ns, clean_dep


def _run_live_kubectl_mutation(action_type: str, ns: str, dep: str, replicas: int | None, dry_run: bool) -> bool:
    if dry_run or not is_k8s_live_enabled():
        return False
    if not (kubectl := shutil.which("kubectl")):
        logger.warning("kubectl not found for live %s; keeping dry_run", action_type)
        return False
    cmd = [kubectl, "--request-timeout", f"{s.MAX_TIMEOUT_SECONDS}s", "-n", ns]
    cmd += ["rollout", "restart", f"deployment/{dep}"] if action_type == s.K8S_RESTART_APPROVAL_ACTION else ["scale", f"deployment/{dep}", f"--replicas={int(replicas or 1)}"]
    subprocess.run(cmd, shell=False, capture_output=True, text=True, timeout=s.MAX_TIMEOUT_SECONDS, check=True)
    return True


def build_phase39_dry_run_preview(action_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Generate mandatory redacted dry-run preview for Phase 39 K8s HITL actions."""
    is_scale = action_type == s.K8S_SCALE_APPROVAL_ACTION
    ns = str(payload.get("namespace") or "devworkspace-ops-crew").strip()
    dep = str(payload.get("deployment_name") or payload.get("deployment") or "").strip()
    replicas = payload.get("replicas") if is_scale else None
    safe_reason, masked = redact_k8s_text(str(payload.get("reason") or ""))
    try:
        ns, dep = _validate_target(ns, dep, replicas=replicas)
        allowed, guard_reason = True, "ok"
    except HTTPException as exc:
        allowed, guard_reason = False, str(exc.detail)
    risk = s.K8S_SCALE_RISK_LEVEL if is_scale else s.K8S_RESTART_RISK_LEVEL
    ttl = s.K8S_SCALE_TTL_SECONDS if is_scale else _RESTART_TTL_SECONDS
    extra = f" replicas={replicas}" if is_scale else ""
    summary = f"[K8s {'Scale' if is_scale else 'Restart'} {risk}] ns='{ns}' deployment='{dep}'{extra} (ttl={ttl}s, allow_auto_approve=False)"
    return {
        "kind": "phase39_k8s_scale" if is_scale else "phase39_k8s_restart",
        "action_type": action_type, "namespace": ns, "deployment_name": dep,
        **({"replicas": replicas} if is_scale else {}),
        "reason": safe_reason, "masked_entities": masked, "guard_allowed": allowed,
        "guard_reason": guard_reason, "risk_level": risk, "allow_auto_approve": False,
        "ttl_seconds": ttl, "executed_write": False, "ledger_sign_required": True, "summary_line": summary,
    }


def _execute_k8s_mutation(action_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    is_scale = action_type == s.K8S_SCALE_APPROVAL_ACTION
    role = _norm_role(payload)
    if (is_scale and role != "admin") or (not is_scale and role not in _RESTART_ROLES):
        req_lbl = "'admin'" if is_scale else "'operator' or 'admin'"
        raise HTTPException(status_code=403, detail=f"{action_type} requires {req_lbl} role.")
    preview = str(payload.get("dry_run_preview") or "").strip()
    if not preview:
        raise HTTPException(status_code=400, detail=f"{action_type} requires dry_run_preview.")
    raw_replicas = payload.get("replicas") if is_scale else None
    if is_scale and raw_replicas is None:
        raise HTTPException(status_code=400, detail=f"{s.ERROR_SCALE_OUT_OF_BOUNDS}: replicas is required.")
    ns, dep = _validate_target(str(payload.get("namespace") or "devworkspace-ops-crew"), str(payload.get("deployment_name") or payload.get("deployment") or ""), replicas=raw_replicas)
    safe_reason, masked = redact_k8s_text(str(payload.get("reason") or ""))
    tenant_id = str(payload.get("tenant_id") or "default").strip() or "default"
    risk = s.K8S_SCALE_RISK_LEVEL if is_scale else s.K8S_RESTART_RISK_LEVEL
    ttl = s.K8S_SCALE_TTL_SECONDS if is_scale else _RESTART_TTL_SECONDS
    ref_id = f"p39_{uuid4().hex[:10]}"
    receipt = _PHASE39_LEDGER_SIGNER.append_receipt(tenant_id, ref_id, {
        "action_id": ref_id, "action_type": action_type, "risk_level": risk,
        "namespace": ns, "deployment_name": dep, **({"replicas": int(raw_replicas)} if is_scale else {}),
        "reason": safe_reason, "dry_run_preview": preview, "masked_entities": masked,
    })
    executed = _run_live_kubectl_mutation(action_type, ns, dep, raw_replicas, bool(payload.get("dry_run", True)))
    entry: dict[str, Any] = {
        "mode": "live" if executed else "dry_run", "action_type": action_type, "execution_ref": ref_id,
        "tenant_id": tenant_id, "namespace": ns, "deployment_name": dep,
        **({"replicas": int(raw_replicas)} if is_scale else {}),
        "reason": safe_reason, "risk_level": risk, "allow_auto_approve": False, "ttl_seconds": ttl,
        "executed_write": executed, "masked_entities": masked, "ledger_sign_required": True,
        "ledger_signature": receipt.jws_signature, "ledger_receipt": receipt.model_dump(mode="json"),
        "executed_at": datetime.now(UTC).isoformat(),
    }
    EXECUTED_PHASE39_ACTIONS.append(entry)
    return entry


def execute_k8s_rollout_restart(payload: dict[str, Any]) -> dict[str, Any]:
    """Execute HIGH-risk HITL rollout restart for an allowlisted deployment."""
    return _execute_k8s_mutation(s.K8S_RESTART_APPROVAL_ACTION, payload)


def execute_k8s_scale_deployment(payload: dict[str, Any]) -> dict[str, Any]:
    """Execute CRITICAL admin-only HITL deployment scale (1..5 replicas) with signed receipt."""
    return _execute_k8s_mutation(s.K8S_SCALE_APPROVAL_ACTION, payload)


PHASE39_HANDLERS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    s.K8S_RESTART_APPROVAL_ACTION: execute_k8s_rollout_restart,
    s.K8S_SCALE_APPROVAL_ACTION: execute_k8s_scale_deployment,
}

__all__ = [
    "EXECUTED_PHASE39_ACTIONS", "PHASE39_HANDLERS", "build_phase39_dry_run_preview",
    "execute_k8s_rollout_restart", "execute_k8s_scale_deployment", "get_phase39_ledger_signer",
]
