"""Phase 48B MCP Tool #96: oref_continuity_ops (K8s freeze, SLO tag, UPS check, HITL v2)."""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable
from typing import Any
from uuid import uuid4

import httpx

from services.local_pc_bridge.security_guard import compute_bridge_hmac
from services.mcp_server_service.k8s_cluster_client import validate_k8s_guardrails
from shared.rbac_phase48b_oref import PHASE48B_OREF_WRITE_ROLES
from shared.schemas_phase39_k8s import K8sOpsError
from shared.schemas_phase48b_oref import (
    FORBIDDEN,
    K8S_RESOURCE_DENIED,
    OREF_CONTINUITY_AUTORESPONDER_ACTION,
    OREF_CONTINUITY_FREEZE_K8S_ACTION,
    OREF_CONTINUITY_READ_ACTIONS,
    OREF_CONTINUITY_TAG_SLO_ACTION,
    OREF_CONTINUITY_WRITE_ACTIONS,
    OREF_V4_DISCLAIMER,
    OREF_V4_INVALID_INPUT,
    OREF_V4_TENANT_REQUIRED,
    OrefContinuityResult,
    mask_pii_text,
    wrap_untrusted_oref_v4a,
)

OREF_CONTINUITY_ALLOWED_ACTIONS: frozenset[str] = OREF_CONTINUITY_READ_ACTIONS | OREF_CONTINUITY_WRITE_ACTIONS
MAX_CONTINUITY_HITL_PROPOSALS = 500
OREF_CONTINUITY_HITL_PROPOSALS: list[dict[str, Any]] = []


def reset_oref_continuity_state() -> None:
    """Clear in-memory continuity HITL proposals (tests only)."""
    OREF_CONTINUITY_HITL_PROPOSALS.clear()


def _err(status_code: int, code: str, message: str, *, action: str, tenant_id: str = "") -> dict[str, Any]:
    safe_msg = mask_pii_text(message)
    return OrefContinuityResult(
        ok=False, action=action, tenant_id=tenant_id, status_code=status_code, error_code=code,
        read_only=action in OREF_CONTINUITY_READ_ACTIONS, executed_write=False,
        message=safe_msg, untrusted_data=wrap_untrusted_oref_v4a(safe_msg),
        safety_disclaimer=OREF_V4_DISCLAIMER,
    ).model_dump(mode="json")


def _probe_local_pc_bridge() -> dict[str, Any] | None:
    if os.getenv("PC_BRIDGE_ENABLED", "false").strip().lower() not in {"1", "true", "yes"}:
        return None
    url = os.getenv("PC_BRIDGE_URL", "").strip().rstrip("/")
    secret = os.getenv("PC_BRIDGE_SECRET", "").strip()
    if not url or not secret:
        return None
    ts = str(int(time.time()))
    sig = compute_bridge_hmac(secret, ts, "GET", "/pc/health/metrics", b"")
    try:
        with httpx.Client(timeout=1.5) as client:
            resp = client.get(f"{url}/pc/health/metrics", headers={"X-Bridge-Timestamp": ts, "X-Bridge-Signature": sig})
        if resp.status_code != 200:
            return None
        d = resp.json()
        ups = str(d.get("ups_status") or ("ac_online" if d.get("power_plugged") else "unknown"))
        rec = "save_immediately" if ups == "battery_low" else ("ok" if ups in ("ac_online", "ac_charging") else "monitor")
        return {"mode": "live", "ups_status": ups, "recommended_action": rec, "battery_percent": d.get("battery_percent"), "power_plugged": d.get("power_plugged")}
    except Exception:
        return None


def _check_power(power_probe: Callable[[], dict[str, Any]] | None) -> tuple[str, str, str, dict[str, Any]]:
    probe = power_probe if callable(power_probe) else _probe_local_pc_bridge
    try:
        data = probe()
        if isinstance(data, dict):
            mode, ups, rec = str(data.get("mode") or "live"), str(data.get("ups_status") or "unknown"), str(data.get("recommended_action") or "manual_save")
            extra = {k: data[k] for k in ("battery_percent", "power_plugged") if data.get(k) is not None}
            return mode, ups, rec, {"mode": mode, "ups_status": ups, "recommended_action": rec, **extra}
    except Exception:
        pass
    return "offline_fallback", "unknown", "manual_save", {"mode": "offline_fallback", "ups_status": "unknown", "recommended_action": "manual_save"}


def _record_proposal(result: dict[str, Any]) -> dict[str, Any]:
    OREF_CONTINUITY_HITL_PROPOSALS.append(result)
    if len(OREF_CONTINUITY_HITL_PROPOSALS) > MAX_CONTINUITY_HITL_PROPOSALS:
        del OREF_CONTINUITY_HITL_PROPOSALS[:-MAX_CONTINUITY_HITL_PROPOSALS]
    return result


def oref_continuity_ops(
    action: str = "continuity_status",
    tenant_id: str = "default",
    namespace: str = "default",
    deployment: str = "",
    service: str = "",
    incident_id: str = "",
    reason: str = "",
    caller_role: str = "viewer",
    *,
    power_probe: Callable[[], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """MCP Tool #96: Operational continuity checks and HITL v2 K8s/SLO/autoresponder proposals."""
    act = (action or "").strip().lower()
    role = (caller_role or "viewer").strip().lower()
    tid = (tenant_id or "").strip()
    if act not in OREF_CONTINUITY_ALLOWED_ACTIONS:
        return _err(400, OREF_V4_INVALID_INPUT, f"Unsupported action '{act}'.", action=act, tenant_id=tid)
    if not tid:
        return _err(400, OREF_V4_TENANT_REQUIRED, "tenant_id is required.", action=act)

    if act == "pc_power_status":
        mode, ups, rec, payload = _check_power(power_probe)
        return OrefContinuityResult(
            ok=True, action=act, tenant_id=tid, read_only=True, executed_write=False,
            mode=mode, ups_status=ups, recommended_action=rec, checks=payload,
            untrusted_data=wrap_untrusted_oref_v4a(json.dumps(payload, ensure_ascii=False)),
            safety_disclaimer=OREF_V4_DISCLAIMER,
        ).model_dump(mode="json")

    if act == "continuity_status":
        mode, ups, rec, p_extra = _check_power(power_probe)
        checks = {"k8s_guard_active": True, "slo_tagging_ready": True, "autoresponder_ready": True, **{k: p_extra[k] for k in ("battery_percent", "power_plugged") if k in p_extra}}
        return OrefContinuityResult(
            ok=True, action=act, tenant_id=tid, read_only=True, executed_write=False,
            mode=mode, ups_status=ups, recommended_action=rec, checks=checks,
            untrusted_data=wrap_untrusted_oref_v4a(json.dumps(checks, ensure_ascii=False)),
            safety_disclaimer=OREF_V4_DISCLAIMER,
        ).model_dump(mode="json")

    if role not in PHASE48B_OREF_WRITE_ROLES:
        return _err(403, FORBIDDEN, f"{act} requires operator, developer, or admin role.", action=act, tenant_id=tid)

    safe_reason = mask_pii_text(reason)[:512]
    safe_ns = (namespace or "default").strip().lower()
    safe_dep = (deployment or "").strip()
    safe_svc = mask_pii_text(service)[:128]
    safe_inc = mask_pii_text(incident_id)[:128]

    if act == "propose_k8s_freeze":
        try:
            validated_ns, _res, _v = validate_k8s_guardrails(safe_ns, "deployments", "get", deployment_name=safe_dep or None)
        except K8sOpsError as exc:
            return _err(exc.status_code, exc.code if exc.code else K8S_RESOURCE_DENIED, str(exc), action=act, tenant_id=tid)
        if safe_dep.lower() in ("secrets", "secret", "configmaps", "configmap", "kube-system"):
            return _err(403, K8S_RESOURCE_DENIED, f"{K8S_RESOURCE_DENIED}: target '{safe_dep}' is denied.", action=act, tenant_id=tid)
        hitl_action, risk, ttl, prop_id = OREF_CONTINUITY_FREEZE_K8S_ACTION, "HIGH", 600, f"orefk8s_{uuid4().hex[:10]}"
        target = safe_dep or "all-deployments"
        preview = {
            "proposal_id": prop_id, "tenant_id": tid, "namespace": validated_ns, "deployment": target,
            "reason": safe_reason, "ttl_seconds": ttl,
            "draft_message_he": f"הצעת הקפאת פריסות ב-K8s עבור '{target}' במרחב '{validated_ns}' עקב מצב חירום.",
            "summary": f"הקפאת פריסות {validated_ns}/{target} — ממתין לאישור HITL HIGH",
        }
    elif act == "propose_slo_tag":
        hitl_action, risk, ttl, prop_id = OREF_CONTINUITY_TAG_SLO_ACTION, "MEDIUM", 900, f"orefslo_{uuid4().hex[:10]}"
        preview = {
            "proposal_id": prop_id, "tenant_id": tid, "service": safe_svc or "ops-agent-service",
            "incident_id": safe_inc, "tag": "oref_emergency_window", "reason": safe_reason, "ttl_seconds": ttl,
            "draft_message_he": f"תיוג חלון שגיאות SLO עבור '{safe_svc or 'ops-agent-service'}' כאירוע חירום פיקוד העורף.",
            "summary": f"תיוג SLO לשירות {safe_svc or 'ops-agent-service'} — ממתין לאישור HITL",
        }
    else:
        hitl_action, risk, ttl, prop_id = OREF_CONTINUITY_AUTORESPONDER_ACTION, "MEDIUM", 900, f"orefarp_{uuid4().hex[:10]}"
        preview = {
            "proposal_id": prop_id, "tenant_id": tid, "service": safe_svc or "general",
            "reason": safe_reason, "ttl_seconds": ttl,
            "draft_message_he": "שלום, אני במרחב מוגן בהתאם להנחיות פיקוד העורף ואשוב אליכם בהקדם האפשרי.",
            "summary": "הפעלת טיוטת מענה אוטומטי לחירום — ממתין לאישור HITL",
        }

    res = OrefContinuityResult(
        ok=True, action=act, tenant_id=tid, status_code=200, read_only=False, executed_write=False,
        mode="offline_fallback", risk_level=risk, ttl_seconds=ttl, hitl_action_type=hitl_action,
        allow_auto_approve=False, dry_run_preview=preview, message="pending_hitl",
        untrusted_data=wrap_untrusted_oref_v4a(json.dumps(preview, ensure_ascii=False)),
        safety_disclaimer=OREF_V4_DISCLAIMER,
    ).model_dump(mode="json")
    return _record_proposal(res)


__all__ = [
    "MAX_CONTINUITY_HITL_PROPOSALS", "OREF_CONTINUITY_ALLOWED_ACTIONS",
    "OREF_CONTINUITY_HITL_PROPOSALS", "oref_continuity_ops", "reset_oref_continuity_state",
]
