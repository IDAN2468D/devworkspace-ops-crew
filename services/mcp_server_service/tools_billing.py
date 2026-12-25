"""Phase 35C MCP Tool #80: saas_billing_entitlements (admin-only plan override + HITL)."""

from __future__ import annotations

import logging
import os
from typing import Any
from urllib.parse import quote

import httpx

from services.billing_service.entitlements import (
    check_and_consume_quota,
    get_status,
    get_usage,
)
from shared.schemas_phase35_billing import PlanOverrideDraftRequest, PlanTier, QuotaCheckRequest
from shared.schemas_phase35_subs import mask_pan
from shared.schemas_phase35_vehicle import mask_israeli_id, mask_license_plate

logger = logging.getLogger(__name__)
SUPPORTED_BILLING_ACTIONS: frozenset[str] = frozenset({
    "get_status",
    "get_usage",
    "check_quota",
    "propose_plan_override",
})
_VALID_PLANS: frozenset[str] = frozenset({"free", "pro", "enterprise"})


def _mask_pii(text: str) -> str:
    return mask_license_plate(mask_israeli_id(mask_pan(text or "")))


def _err(status_code: int, error_code: str, message: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {
        "ok": False,
        "status_code": status_code,
        "error_code": error_code,
        "supported_actions": sorted(SUPPORTED_BILLING_ACTIONS),
    }
    if message:
        out["error"] = message
    return out


def _http_call(
    method: str,
    path: str,
    tenant_id: str,
    json_body: dict[str, Any] | None = None,
) -> tuple[int, dict[str, Any]] | None:
    enabled = os.getenv("BILLING_SERVICE_ENABLED", "false").strip().lower() in {"1", "true", "yes"}
    base_url = os.getenv("BILLING_SERVICE_URL", "").strip().rstrip("/")
    if not (enabled and base_url):
        return None
    timeout = max(0.5, min(float(os.getenv("BILLING_HTTP_TIMEOUT_SECONDS", "5.0")), 15.0))
    try:
        with httpx.Client(timeout=timeout) as client:
            resp = client.request(
                method,
                f"{base_url}{path}",
                json=json_body,
                headers={"X-Tenant-Id": tenant_id, "X-Tenant-ID": tenant_id},
            )
            if resp.status_code in (200, 429):
                data = resp.json()
                return (resp.status_code, data if isinstance(data, dict) else {})
            resp.raise_for_status()
            return (resp.status_code, resp.json())
    except httpx.HTTPError as exc:
        logger.warning("billing_service unreachable (%s); using local EntitlementStore", exc)
        return None


def saas_billing_entitlements(
    action: str = "get_status",
    tenant_id: str = "default",
    period: str = "",
    mcp_calls: int = 1,
    tokens: int = 0,
    target_plan: str = "",
    reason: str = "",
    requested_by: str = "",
    caller_role: str | None = None,
) -> dict[str, Any]:
    """Query tenant billing status/usage, enforce quotas, or draft admin HITL plan override."""
    act = (action or "").strip().lower()
    tid = (tenant_id or "default").strip() or "default"
    if act not in SUPPORTED_BILLING_ACTIONS:
        return _err(400, "INVALID_ACTION", f"Unsupported action '{act}'.")

    if act == "get_status":
        per = (period or "").strip() or None
        qs = f"tenant_id={quote(tid, safe='')}" + (f"&period={quote(per, safe='')}" if per else "")
        remote = _http_call("GET", f"/api/v1/billing/status?{qs}", tid)
        if remote is not None:
            return {"ok": True, **remote[1]}
        ent = get_status(tenant_id=tid, period=per)
        return {"ok": True, **ent.model_dump(mode="json")}

    if act == "get_usage":
        per = (period or "").strip() or None
        qs = f"tenant_id={quote(tid, safe='')}" + (f"&period={quote(per, safe='')}" if per else "")
        remote = _http_call("GET", f"/api/v1/billing/usage?{qs}", tid)
        if remote is not None:
            return {"ok": True, **remote[1]}
        return get_usage(tenant_id=tid, period=per)

    if act == "check_quota":
        req = QuotaCheckRequest(tenant_id=tid, mcp_calls=max(0, int(mcp_calls)), tokens=max(0, int(tokens)))
        remote = _http_call("POST", "/api/v1/billing/check-quota", tid, req.model_dump(mode="json"))
        if remote is not None:
            code, data = remote
            return {"ok": code == 200, "status_code": code, **data}
        res = check_and_consume_quota(req)
        return {"ok": res.allowed, **res.model_dump(mode="json")}

    # propose_plan_override: strictly admin-only when caller_role is supplied + mandatory HITL
    if caller_role is not None and caller_role.strip().lower() != "admin":
        return _err(403, "FORBIDDEN", "Only 'admin' role may propose a SaaS plan override.")
    plan_key = (target_plan or "").strip().lower()
    if plan_key not in _VALID_PLANS:
        return _err(400, "INVALID_PLAN_TIER", "target_plan must be one of: free, pro, enterprise.")
    plan: PlanTier = plan_key  # type: ignore[assignment]
    draft = PlanOverrideDraftRequest(
        tenant_id=tid,
        target_plan=plan,
        reason=_mask_pii((reason or "").strip())[:500],
        requested_by=_mask_pii((requested_by or "").strip())[:120],
    )
    return {
        "ok": True,
        "tenant_id": tid,
        "target_plan": plan,
        "approval_action": "saas_plan_override",
        "risk_level": "HIGH",
        "ttl_seconds": 900,
        "hitl_required": True,
        "executed": False,
        "allow_auto_approve": False,
        "draft_payload": draft.model_dump(mode="json"),
    }


__all__ = ["SUPPORTED_BILLING_ACTIONS", "saas_billing_entitlements"]
