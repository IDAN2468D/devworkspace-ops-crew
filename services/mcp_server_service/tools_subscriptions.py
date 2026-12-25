"""Phase 35A MCP Tool #78: subscription_vampire_audit (scan, list, burn_summary, HITL cancel draft)."""

from __future__ import annotations

from typing import Any

from services.ops_agent_service.subscription_hunter import (
    get_burn_summary,
    list_subscriptions,
    propose_cancel_draft,
    scan_subscriptions,
)
from shared.schemas_phase35_subs import mask_pan
from shared.schemas_phase35_vehicle import mask_israeli_id

SUPPORTED_SUBS_ACTIONS: frozenset[str] = frozenset({
    "scan",
    "list",
    "burn_summary",
    "propose_cancel_draft",
})


def _err(status_code: int, error_code: str, message: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {
        "ok": False,
        "status_code": status_code,
        "error_code": error_code,
        "supported_actions": sorted(SUPPORTED_SUBS_ACTIONS),
    }
    if message:
        out["error"] = message
    return out


def subscription_vampire_audit(
    action: str = "scan",
    statement_text: str = "",
    rows: list[dict[str, object]] | None = None,
    hike_threshold_pct: float = 10.0,
    vendor: str = "",
    reason: str = "",
    monthly_ils: float = 0.0,
    account_hint: str = "",
    limit: int = 50,
    tenant_id: str = "default",
) -> dict[str, Any]:
    """Audit recurring subscriptions, compute ILS burn, or draft HITL-gated cancellations."""
    act = (action or "").strip().lower()
    tid = (tenant_id or "default").strip() or "default"
    if act not in SUPPORTED_SUBS_ACTIONS:
        return _err(400, "INVALID_ACTION", f"Unsupported action '{act}'.")

    if act == "scan":
        if not (statement_text or "").strip() and not rows:
            return _err(400, "EMPTY_STATEMENT", "statement_text or rows is required for scan.")
        report = scan_subscriptions(
            statement_text=statement_text,
            rows=rows,
            tenant_id=tid,
            hike_threshold_pct=float(hike_threshold_pct),
        )
        return {"ok": True, **report.model_dump(mode="json")}

    if act == "list":
        items = list_subscriptions(tenant_id=tid, limit=max(1, min(int(limit), 200)))
        return {
            "ok": True,
            "tenant_id": tid,
            "read_only": True,
            "count": len(items),
            "subscriptions": [item.model_dump(mode="json") for item in items],
        }

    if act == "burn_summary":
        summary = get_burn_summary(tenant_id=tid)
        return {"ok": True, "read_only": True, **summary.model_dump(mode="json")}

    safe_vendor = mask_israeli_id(mask_pan((vendor or "").strip()))
    if not safe_vendor:
        return _err(400, "MISSING_VENDOR", "vendor is required for propose_cancel_draft.")
    draft = propose_cancel_draft(
        vendor=safe_vendor,
        tenant_id=tid,
        reason=reason,
        monthly_ils=float(monthly_ils),
        account_hint=account_hint,
    )
    return {
        **draft,
        "ok": True,
        "hitl_required": True,
        "executed": False,
        "allow_auto_approve": False,
        "approval_action": "subscription_cancel_draft",
        "risk_level": "HIGH",
        "ttl_seconds": 900,
    }


__all__ = ["SUPPORTED_SUBS_ACTIONS", "subscription_vampire_audit"]
