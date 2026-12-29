"""Phase 39 HITL v2 handlers for k8s_rollout_restart (HIGH) and k8s_scale_deployment (CRITICAL)."""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
from fastapi import HTTPException

from services.audit_service.ledger_signer import AuditLedgerSigner
from services.mcp_server_service import k8s_cluster_client as k8s
from shared import schemas_phase39_k8s as s

logger = logging.getLogger(__name__)
EXECUTED_PHASE39_ACTIONS: list[dict[str, Any]] = []
_PHASE39_LEDGER_SIGNER = AuditLedgerSigner()
_RESTART_ROLES: frozenset[str] = frozenset({"operator", "developer", "admin"})
_RESTART_TTL_SECONDS = 900
_SA_TOKEN_PATH = Path("/var/run/secrets/kubernetes.io/serviceaccount/token")
_SA_CA_PATH = Path("/var/run/secrets/kubernetes.io/serviceaccount/ca.crt")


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
        safe_ns, _res, _v = k8s.validate_k8s_guardrails(ns, resource="deployments", verb="get", deployment_name=clean_dep, replicas=replicas)
    except s.K8sOpsError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return safe_ns, clean_dep


def _patch_in_cluster_k8s(action_type: str, ns: str, dep: str, replicas: int | None, dry_run_param: bool) -> int:
    host = os.getenv("KUBERNETES_SERVICE_HOST", "").strip() or "kubernetes.default.svc"
    port = os.getenv("KUBERNETES_SERVICE_PORT", "443").strip() or "443"
    token = _SA_TOKEN_PATH.read_text(encoding="utf-8").strip()
    verify: str | bool = str(_SA_CA_PATH) if _SA_CA_PATH.exists() else True
    qs = "?dryRun=All" if dry_run_param else ""
    if action_type == s.K8S_RESTART_APPROVAL_ACTION:
        url, ctype = f"https://{host}:{port}/apis/apps/v1/namespaces/{ns}/deployments/{dep}{qs}", "application/strategic-merge-patch+json"
        body: dict[str, Any] = {"spec": {"template": {"metadata": {"annotations": {"kubectl.kubernetes.io/restartedAt": datetime.now(UTC).isoformat()}}}}}
    else:
        url, ctype = f"https://{host}:{port}/apis/apps/v1/namespaces/{ns}/deployments/{dep}/scale{qs}", "application/merge-patch+json"
        body = {"spec": {"replicas": int(replicas or 1)}}
    try:
        with httpx.Client(timeout=s.MAX_TIMEOUT_SECONDS, verify=verify) as client:
            resp = client.patch(url, headers={"Authorization": f"Bearer {token}", "Content-Type": ctype}, json=body)
            resp.raise_for_status()
            return resp.status_code
    except httpx.HTTPStatusError as exc:
        logger.warning("In-cluster K8s PATCH failed HTTP %s for %s/%s", exc.response.status_code, ns, dep)
        raise HTTPException(status_code=exc.response.status_code, detail=f"K8s API PATCH failed: HTTP {exc.response.status_code}") from exc


def _run_live_k8s_mutation(action_type: str, ns: str, dep: str, replicas: int | None, dry_run: bool, dry_run_param: bool = False) -> tuple[bool, str, int | None]:
    ns, dep = _validate_target(ns, dep, replicas=replicas if action_type == s.K8S_SCALE_APPROVAL_ACTION else None)
    if dry_run or not k8s.is_k8s_live_enabled():
        return False, "none", None
    if _SA_TOKEN_PATH.exists():
        return (not dry_run_param), "in_cluster_patch", _patch_in_cluster_k8s(action_type, ns, dep, replicas, dry_run_param)
    if not (kubectl := shutil.which("kubectl")):
        logger.warning("No SA token or kubectl found for live %s; keeping dry_run", action_type)
        return False, "none", None
    cmd = [kubectl, "--request-timeout", f"{s.MAX_TIMEOUT_SECONDS}s", "-n", ns]
    cmd += ["rollout", "restart", f"deployment/{dep}"] if action_type == s.K8S_RESTART_APPROVAL_ACTION else ["scale", f"deployment/{dep}", f"--replicas={int(replicas or 1)}"]
    if dry_run_param:
        cmd.append("--dry-run=server")
    subprocess.run(cmd, shell=False, capture_output=True, text=True, timeout=s.MAX_TIMEOUT_SECONDS, check=True)
    return (not dry_run_param), "kubectl", 200


def build_phase39_dry_run_preview(action_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Generate mandatory redacted dry-run preview for Phase 39 K8s HITL actions."""
    is_scale = action_type == s.K8S_SCALE_APPROVAL_ACTION
    ns, dep = str(payload.get("namespace") or "devworkspace-ops-crew").strip(), str(payload.get("deployment_name") or payload.get("deployment") or "").strip()
    replicas, (safe_reason, masked) = (payload.get("replicas") if is_scale else None), k8s.redact_k8s_text(str(payload.get("reason") or ""))
    try:
        ns, dep = _validate_target(ns, dep, replicas=replicas)
        allowed, guard_reason = True, "ok"
    except HTTPException as exc:
        allowed, guard_reason = False, str(exc.detail)
    risk, ttl = (s.K8S_SCALE_RISK_LEVEL, s.K8S_SCALE_TTL_SECONDS) if is_scale else (s.K8S_RESTART_RISK_LEVEL, _RESTART_TTL_SECONDS)
    extra = f" replicas={replicas}" if is_scale else ""
    summary = f"[K8s {'Scale' if is_scale else 'Restart'} {risk}] ns='{ns}' deployment='{dep}'{extra} (ttl={ttl}s, allow_auto_approve=False)"
    return {
        "kind": "phase39_k8s_scale" if is_scale else "phase39_k8s_restart", "action_type": action_type,
        "namespace": ns, "deployment_name": dep, **({"replicas": replicas} if is_scale else {}),
        "reason": safe_reason, "masked_entities": masked, "guard_allowed": allowed, "guard_reason": guard_reason,
        "risk_level": risk, "allow_auto_approve": False, "ttl_seconds": ttl, "executed_write": False,
        "ledger_sign_required": True, "summary_line": summary,
    }


def _execute_k8s_mutation(action_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    is_scale, role = action_type == s.K8S_SCALE_APPROVAL_ACTION, _norm_role(payload)
    if (is_scale and role != "admin") or (not is_scale and role not in _RESTART_ROLES):
        raise HTTPException(status_code=403, detail=f"{action_type} requires {'admin' if is_scale else 'operator or admin'} role.")
    if not (preview := str(payload.get("dry_run_preview") or "").strip()):
        raise HTTPException(status_code=400, detail=f"{action_type} requires dry_run_preview.")
    raw_replicas = payload.get("replicas") if is_scale else None
    if is_scale and raw_replicas is None:
        raise HTTPException(status_code=400, detail=f"{s.ERROR_SCALE_OUT_OF_BOUNDS}: replicas is required.")
    ns, dep = _validate_target(str(payload.get("namespace") or "devworkspace-ops-crew"), str(payload.get("deployment_name") or payload.get("deployment") or ""), replicas=raw_replicas)
    safe_reason, masked = k8s.redact_k8s_text(str(payload.get("reason") or ""))
    tenant_id, ref_id = (str(payload.get("tenant_id") or "default").strip() or "default"), f"p39_{uuid4().hex[:10]}"
    risk, ttl = (s.K8S_SCALE_RISK_LEVEL, s.K8S_SCALE_TTL_SECONDS) if is_scale else (s.K8S_RESTART_RISK_LEVEL, _RESTART_TTL_SECONDS)
    receipt = _PHASE39_LEDGER_SIGNER.append_receipt(tenant_id, ref_id, {
        "action_id": ref_id, "action_type": action_type, "risk_level": risk, "namespace": ns, "deployment_name": dep,
        **({"replicas": int(raw_replicas)} if is_scale else {}), "reason": safe_reason, "dry_run_preview": preview, "masked_entities": masked,
    })
    dry_run, dry_run_param = bool(payload.get("dry_run", True)), bool(payload.get("dry_run_param", False))
    executed, api_mode, http_status = _run_live_k8s_mutation(action_type, ns, dep, raw_replicas, dry_run, dry_run_param)
    entry: dict[str, Any] = {
        "mode": "live" if api_mode != "none" else "dry_run", "k8s_api_mode": api_mode, "k8s_dry_run_all": dry_run_param,
        "k8s_http_status": http_status, "action_type": action_type, "execution_ref": ref_id, "tenant_id": tenant_id,
        "namespace": ns, "deployment_name": dep, **({"replicas": int(raw_replicas)} if is_scale else {}),
        "reason": safe_reason, "risk_level": risk, "allow_auto_approve": False, "ttl_seconds": ttl, "executed_write": executed,
        "masked_entities": masked, "ledger_sign_required": True, "ledger_signature": receipt.jws_signature,
        "ledger_receipt": receipt.model_dump(mode="json"), "executed_at": datetime.now(UTC).isoformat(),
    }
    EXECUTED_PHASE39_ACTIONS.append(entry)
    return entry


def execute_k8s_rollout_restart(payload: dict[str, Any]) -> dict[str, Any]: return _execute_k8s_mutation(s.K8S_RESTART_APPROVAL_ACTION, payload)  # noqa: E704
def execute_k8s_scale_deployment(payload: dict[str, Any]) -> dict[str, Any]: return _execute_k8s_mutation(s.K8S_SCALE_APPROVAL_ACTION, payload)  # noqa: E704


PHASE39_HANDLERS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {s.K8S_RESTART_APPROVAL_ACTION: execute_k8s_rollout_restart, s.K8S_SCALE_APPROVAL_ACTION: execute_k8s_scale_deployment}
__all__ = ["EXECUTED_PHASE39_ACTIONS", "PHASE39_HANDLERS", "build_phase39_dry_run_preview", "execute_k8s_rollout_restart", "execute_k8s_scale_deployment", "get_phase39_ledger_signer"]
