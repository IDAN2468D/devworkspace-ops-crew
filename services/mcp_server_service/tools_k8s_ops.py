"""Phase 39 MCP Tool #85: k8s_cluster_ops (bounded read-only + HIGH/CRITICAL HITL proposals)."""

from __future__ import annotations

import logging
import os
from typing import Any
from uuid import uuid4

import httpx

from services.audit_service.ledger_signer import AuditLedgerSigner
from services.mcp_server_service.k8s_cluster_client import (
    execute_k8s_read,
    is_k8s_live_enabled,
    redact_k8s_text,
    validate_k8s_guardrails,
)
from shared import schemas_phase39_k8s as s

logger = logging.getLogger(__name__)
K8S_RESTART_ROLES: frozenset[str] = frozenset({"operator", "developer", "admin"})
K8S_SCALE_ROLES: frozenset[str] = frozenset({"admin"})
K8S_RESTART_TTL_SECONDS = 900
K8S_HITL_PROPOSALS: list[dict[str, Any]] = []
_K8S_LEDGER_SIGNER = AuditLedgerSigner()


def get_k8s_ledger_signer() -> AuditLedgerSigner:
    """Return AuditLedgerSigner used to sign Phase 39 HITL mutation proposals."""
    return _K8S_LEDGER_SIGNER


def _err(status_code: int, error_code: str, message: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {
        "ok": False, "status_code": status_code, "error_code": error_code,
        "hitl_enqueued": False, "executed_write": False,
        "supported_actions": list(s.K8S_ALLOWED_ACTIONS),
    }
    if message:
        out["error"] = message
    return out


def _enqueue_hitl_live(
    hitl_url: str, approval_action: str, ref_id: str, tenant_id: str, summary: str, ttl: int, payload: dict[str, Any],
) -> tuple[str | None, int, str | None]:
    body = {
        "agent_name": "KubernetesClusterOpsAgent", "action_type": approval_action,
        "summary": summary, "tenant_id": tenant_id, "ttl_seconds": ttl,
        "idempotency_key": ref_id, "auto_approve": False, "payload": payload,
    }
    headers = {"X-Tenant-ID": tenant_id, "Idempotency-Key": ref_id}
    try:
        with httpx.Client(timeout=10.0) as client:
            resp = client.post(f"{hitl_url.rstrip('/')}/api/v1/hitl/enqueue", json=body, headers=headers)
            resp.raise_for_status()
            data = resp.json() if resp.content else {}
        action_id = str(data.get("action_id") or "").strip()
        if not action_id:
            return None, 502, "hitl-service response missing action_id"
        return action_id, resp.status_code, None
    except httpx.HTTPStatusError as exc:
        logger.warning("HITL enqueue HTTP %s for %s", exc.response.status_code, approval_action)
        return None, exc.response.status_code, f"HTTP {exc.response.status_code}"
    except Exception as exc:
        logger.warning("HITL enqueue failed for %s: %s", approval_action, type(exc).__name__)
        return None, 502, type(exc).__name__


def _propose_mutation(
    action: str, namespace: str, deployment_name: str, replicas: int | None, reason: str,
    tenant_id: str, role: str, resource: str, verb: str, timeout_seconds: float,
    use_mock: bool | None = None,
) -> dict[str, Any]:
    is_scale = action == "propose_scale"
    allowed_roles = K8S_SCALE_ROLES if is_scale else K8S_RESTART_ROLES
    if role not in allowed_roles:
        msg = "Only 'admin' role may invoke propose_scale." if is_scale else "propose_restart requires 'operator' or 'admin' role."
        return _err(403, "FORBIDDEN", msg)
    dep = (deployment_name or "").strip()
    if not dep:
        return _err(400, "MISSING_DEPLOYMENT_NAME", f"deployment_name is required for {action}.")
    if is_scale and (replicas is None or isinstance(replicas, bool)):
        return _err(400, s.ERROR_SCALE_OUT_OF_BOUNDS, f"replicas must be an integer in [{s.SCALE_MIN}, {s.SCALE_MAX}].")
    ns, _res, _v = validate_k8s_guardrails(
        namespace, resource=resource or "deployments", verb=verb, deployment_name=dep,
        timeout_seconds=timeout_seconds, replicas=replicas if is_scale else None,
    )
    default_reason = f"Scale {dep} to {replicas}" if is_scale else f"Rollout restart {dep}"
    safe_reason, masked = redact_k8s_text((reason or default_reason).strip()[:500])
    risk = s.K8S_SCALE_RISK_LEVEL if is_scale else s.K8S_RESTART_RISK_LEVEL
    ttl = s.K8S_SCALE_TTL_SECONDS if is_scale else K8S_RESTART_TTL_SECONDS
    approval_action = s.K8S_SCALE_APPROVAL_ACTION if is_scale else s.K8S_RESTART_APPROVAL_ACTION
    ref_id = f"{'k8sscl' if is_scale else 'k8srst'}_{uuid4().hex[:10]}"
    extra = f" replicas={int(replicas)}" if is_scale else ""
    preview = f"[K8s {'Scale' if is_scale else 'Restart'} {risk}] ns='{ns}' deployment='{dep}'{extra} reason='{safe_reason}' (ttl={ttl}s, allow_auto_approve=False)"
    rollback_plan = f"kubectl scale deployment/{dep} -n {ns} --replicas=<prev>" if is_scale else f"kubectl rollout undo deployment/{dep} -n {ns}"
    signed_payload: dict[str, Any] = {
        "action_id": ref_id, "action_type": approval_action, "risk_level": risk,
        "ttl_seconds": ttl, "allow_auto_approve": False, "tenant_id": tenant_id, "role": role,
        "namespace": ns, "deployment_name": dep, "reason": safe_reason,
        "dry_run_preview": preview, "rollback_plan": rollback_plan, "masked_entities": masked,
        **({"replicas": int(replicas)} if is_scale else {}),
    }
    receipt = _K8S_LEDGER_SIGNER.append_receipt(tenant_id, ref_id, signed_payload)
    hitl_url = os.getenv("HITL_SERVICE_URL", "").strip()
    live_enqueue = bool(hitl_url) and is_k8s_live_enabled() and use_mock is not True
    hitl_approval_id: str | None = None
    if live_enqueue:
        hitl_payload = {**signed_payload, "ledger_signature": receipt.jws_signature, "dry_run": False}
        hitl_approval_id, sc, err = _enqueue_hitl_live(hitl_url, approval_action, ref_id, tenant_id, preview, ttl, hitl_payload)
        if err is not None:
            return _err(sc, "HITL_ENQUEUE_FAILED", f"Failed to enqueue HITL action: {err}")
    proposal: dict[str, Any] = {
        "ok": True, "status_code": 200, "status": "pending_hitl", "mode": "live" if live_enqueue else "mock",
        "proposal_id": ref_id, "hitl_approval_id": hitl_approval_id, "tenant_id": tenant_id,
        "namespace": ns, "deployment_name": dep, **({"replicas": int(replicas)} if is_scale else {}),
        "reason": safe_reason, "dry_run_preview": preview, "masked_entities": masked,
        "approval_action": approval_action, "risk_level": risk, "allow_auto_approve": False,
        "ttl_seconds": ttl, "hitl_required": True, "hitl_enqueued": True, "executed_write": False,
        "ledger_signature": receipt.jws_signature, "ledger_receipt": receipt.model_dump(mode="json"),
    }
    K8S_HITL_PROPOSALS.append(proposal)
    return proposal


def k8s_cluster_ops(
    action: str = "status", namespace: str = "devworkspace-ops-crew", pod_name: str = "",
    deployment_name: str = "", container: str = "", tail_lines: int = 50, limit: int = s.MAX_ITEMS,
    replicas: int | None = None, reason: str = "", resource: str = "", verb: str = "get",
    tenant_id: str = "default", caller_role: str = "viewer", *,
    timeout_seconds: float = float(s.MAX_TIMEOUT_SECONDS), use_mock: bool | None = None,
    raw_logs_override: str | None = None,
) -> dict[str, Any]:
    """Bounded read-only K8s inspection or RBAC-gated HITL restart/scale proposals."""
    act = (action or "").strip().lower()
    tid = (tenant_id or "default").strip() or "default"
    role = (caller_role or "viewer").strip().lower()
    if act in s.DENIED_VERBS or act in s.DENIED_RESOURCES:
        return _err(403, s.ERROR_RESOURCE_DENIED, f"{s.ERROR_RESOURCE_DENIED}: action '{act}' is forbidden.")
    if act not in s.K8S_ALLOWED_ACTIONS:
        return _err(400, "INVALID_ACTION", f"Unsupported action '{act}'.")
    try:
        if act in s.K8S_WRITE_ACTIONS:
            return _propose_mutation(act, namespace, deployment_name, replicas, reason, tid, role, resource, verb, timeout_seconds, use_mock=use_mock)
        res = execute_k8s_read(
            act, namespace, pod_name=pod_name or None, deployment_name=deployment_name or None,
            container=container or None, tail_lines=tail_lines, limit=limit,
            timeout_seconds=timeout_seconds, resource=resource or None, verb=verb,
            tenant_id=tid, use_mock=use_mock, raw_logs_override=raw_logs_override,
        )
        return {"ok": True, "status_code": 200, **res.model_dump(mode="json")}
    except s.K8sOpsError as exc:
        return _err(exc.status_code, exc.code, str(exc)[:240])
    except ValueError as exc:
        return _err(400, "INVALID_K8S_REQUEST", str(exc)[:200])
    except Exception as exc:
        logger.warning("k8s_cluster_ops failed: %s", type(exc).__name__)
        return _err(502, "K8S_EXECUTION_ERROR", "Kubernetes operation failed safely.")


__all__ = [
    "K8S_HITL_PROPOSALS", "K8S_RESTART_ROLES", "K8S_RESTART_TTL_SECONDS",
    "K8S_SCALE_ROLES", "get_k8s_ledger_signer", "k8s_cluster_ops",
]
