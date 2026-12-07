"""Phase 9 HITL action handlers: finance/market updates and admin-only service restart."""

from __future__ import annotations

import os
import subprocess
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from fastapi import HTTPException

from shared.rbac import check_ops_restart_permission

ALLOWED_RESTART_SERVICES: frozenset[str] = frozenset({
    "api-gateway", "audit-service", "auth-service", "hitl-service", "mcp-server-service",
    "notification-service", "ops-agent-service", "rag-service", "scheduler-service", "search-service",
})

EXECUTED_PHASE9_ACTIONS: list[dict[str, Any]] = []


def _record_phase9(
    action_type: str,
    target: str,
    details: dict[str, Any],
    *,
    mode: str = "dry_run",
    reversible: bool = True,
    compensating_action: str | None = None,
    rollback_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    ref_id = f"p9_{uuid4().hex[:10]}"
    entry: dict[str, Any] = {
        "mode": mode,
        "action_type": action_type,
        "execution_ref": ref_id,
        "target": target,
        "executed_at": datetime.now(UTC).isoformat(),
        **details,
        "rollback_payload": {
            "reversible": reversible,
            "compensating_action": compensating_action,
            "execution_ref": ref_id,
            **(rollback_meta or {}),
        },
    }
    EXECUTED_PHASE9_ACTIONS.append(entry)
    return entry


def execute_market_alert_rule_update(payload: dict[str, Any]) -> dict[str, Any]:
    symbol = str(payload.get("symbol") or "USDILS").strip().upper()
    threshold_pct = float(payload.get("threshold_pct") or 3.0)
    channel = str(payload.get("channel") or "telegram").strip().lower()
    tenant_id = str(payload.get("tenant_id") or "default")
    details = {"updated": True, "symbol": symbol, "threshold_pct": threshold_pct, "channel": channel, "tenant_id": tenant_id}
    return _record_phase9(
        "market_alert_rule_update",
        symbol,
        details,
        compensating_action="revert_market_alert_rule",
        rollback_meta={"symbol": symbol, "previous_threshold_pct": payload.get("previous_threshold_pct")},
    )


def execute_finance_budget_adjustment(payload: dict[str, Any]) -> dict[str, Any]:
    category = str(payload.get("category") or "subscriptions").strip()
    period = str(payload.get("period") or "current_month").strip()
    new_limit_ils = float(payload.get("new_limit_ils") or payload.get("baseline_ils") or 0.0)
    flagged = list(payload.get("flagged_subscriptions") or [])
    tenant_id = str(payload.get("tenant_id") or "default")
    details = {
        "adjusted": True, "category": category, "period": period,
        "new_limit_ils": new_limit_ils, "flagged_subscriptions": flagged, "tenant_id": tenant_id,
    }
    return _record_phase9(
        "finance_budget_adjustment",
        category,
        details,
        compensating_action="restore_finance_budget",
        rollback_meta={"category": category, "previous_limit_ils": payload.get("previous_limit_ils")},
    )


def _run_ops_restart_adapter(service_name: str, mode: str) -> tuple[str, list[str], str]:
    namespace = os.getenv("K8S_NAMESPACE", "ops-crew").strip() or "ops-crew"
    if mode == "docker":
        cmd = ["docker", "compose", "restart", service_name]
    elif mode == "k8s":
        cmd = ["kubectl", "rollout", "restart", f"deployment/{service_name}", "-n", namespace]
    else:
        return "mock", ["mock", "restart", service_name], f"Mock restart completed for {service_name}"

    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15, check=False)
        if proc.returncode == 0:
            return mode, cmd, (proc.stdout or f"Restarted {service_name} via {mode}").strip()
        fallback_msg = (proc.stderr or proc.stdout or "adapter command failed").strip()
        return "mock_fallback", cmd, f"Fallback to mock after {mode} error: {fallback_msg[:180]}"
    except Exception as exc:
        return "mock_fallback", cmd, f"Fallback to mock ({mode} unavailable): {exc}"


def execute_ops_service_restart(payload: dict[str, Any]) -> dict[str, Any]:
    raw_role = payload.get("role") or payload.get("user_role") or payload.get("requested_by_role")
    if not check_ops_restart_permission(raw_role):
        raise HTTPException(
            status_code=403,
            detail="ops_service_restart is restricted to 'admin' role only.",
        )

    service_name = str(payload.get("service_name") or "").strip().lower()
    if service_name not in ALLOWED_RESTART_SERVICES:
        raise HTTPException(
            status_code=400,
            detail=f"Service '{service_name}' is not in ALLOWED_RESTART_SERVICES.",
        )

    raw_mode = str(payload.get("control_mode") or os.getenv("OPS_CONTROL_MODE", "mock")).strip().lower()
    control_mode = raw_mode if raw_mode in {"mock", "docker", "k8s"} else "mock"
    executed_mode, cmd, output = _run_ops_restart_adapter(service_name, control_mode)
    return _record_phase9(
        "ops_service_restart",
        service_name,
        {
            "restarted": True,
            "service_name": service_name,
            "control_mode": control_mode,
            "command": cmd,
            "output": output,
            "reason": str(payload.get("reason") or "manual_ops_restart"),
            "requested_by": str(payload.get("requested_by") or "admin"),
            "tenant_id": str(payload.get("tenant_id") or "default"),
        },
        mode=executed_mode,
        reversible=False,
        rollback_meta={"service_name": service_name, "reason": "Service restarts require re-deploy or rollback"},
    )


def build_phase9_dry_run_preview(action_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Generate a structured dry-run preview for Phase 9 HITL actions."""
    target = str(payload.get("service_name") or payload.get("symbol") or payload.get("category") or action_type)
    return {
        "kind": "phase9_finance_ops",
        "action_type": action_type,
        "target": target,
        "payload_keys": sorted(str(k) for k in payload.keys()),
        "summary_line": f"[Phase 9 Dry-Run] {action_type} -> {target}",
    }


PHASE9_HANDLERS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "market_alert_rule_update": execute_market_alert_rule_update,
    "finance_budget_adjustment": execute_finance_budget_adjustment,
    "ops_service_restart": execute_ops_service_restart,
}
