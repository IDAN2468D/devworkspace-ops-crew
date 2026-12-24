"""MCP Gateway tool #65: israel_lifeops_radar (Smart Bills & Gov Radar, Phase 27)."""

from __future__ import annotations

import os
from typing import Any

import httpx

from services.israel_lifeops_service.bills_radar import (
    DEFAULT_BILLS_STORE,
    BillNotFoundError,
    BillsRadarStore,
)
from shared.rbac import check_tool_rbac
from shared.schemas_israel_bills import ILBillIngestRequest, ILDisputeDraftRequest

_ALLOWED_ROLES = frozenset({"operator", "developer", "admin"})


def _service_url() -> tuple[str | None, float]:
    enabled = os.getenv("ISRAEL_LIFEOPS_ENABLED", "false").strip().lower() in {"1", "true", "yes"}
    url = os.getenv("ISRAEL_LIFEOPS_SERVICE_URL", "").strip().rstrip("/")
    timeout = max(0.5, min(float(os.getenv("IL_HTTP_TIMEOUT_SECONDS", "5.0")), 15.0))
    return (url if (enabled and url) else None), timeout


def _http_call(method: str, path: str, *, params: dict[str, Any] | None = None, body: dict[str, Any] | None = None) -> tuple[int, dict[str, Any]] | None:
    base_url, timeout = _service_url()
    if not base_url:
        return None
    try:
        with httpx.Client(timeout=timeout) as client:
            resp = client.request(method, f"{base_url}{path}", params=params, json=body)
            return resp.status_code, resp.json()
    except Exception:
        return None


def israel_lifeops_radar(
    action: str = "radar",
    tenant_id: str = "default",
    role: str = "operator",
    trigger_source: str = "user",
    bill_sha256: str = "",
    category: str = "",
    provider: str = "",
    amount_ils: float = 0.0,
    due_date: str | None = None,
    billing_period: str = "",
    notes: str = "",
    bill_id: str = "",
    reason: str = "",
    *,
    store: BillsRadarStore | None = None,
) -> dict[str, Any]:
    """Query Israeli bills/renewals radar, ingest a bill, or draft a HITL-gated Hebrew dispute."""
    norm_role = (role or "viewer").strip().lower()
    rbac_role = "developer" if norm_role == "operator" else norm_role
    allowed, rbac_reason = check_tool_rbac(
        rbac_role, "israel_lifeops_radar", trigger_source=trigger_source
    )
    if not allowed or norm_role not in _ALLOWED_ROLES:
        return {
            "ok": False,
            "status_code": 403,
            "error_code": "FORBIDDEN",
            "detail": rbac_reason if not allowed else f"role_forbidden:{norm_role}:israel_lifeops_radar",
        }

    act = (action or "radar").strip().lower()
    active_store = store or DEFAULT_BILLS_STORE

    if act == "radar":
        if store is None and (res := _http_call("GET", "/api/v1/il/bills/radar", params={"tenant_id": tenant_id})) is not None:
            return {**res[1], "status_code": res[0]} if res[0] >= 400 else res[1]
        summary, _ = active_store.radar(tenant_id=tenant_id)
        return summary.model_dump(mode="json")

    if act == "ingest":
        if not bill_sha256.strip() or not category.strip() or not provider.strip():
            return {"ok": False, "status_code": 422, "error_code": "MISSING_BILL_FIELDS"}
        try:
            req = ILBillIngestRequest(
                bill_sha256=bill_sha256, category=category, provider=provider,
                amount_ils=amount_ils, due_date=due_date, billing_period=billing_period,
                notes=notes, tenant_id=tenant_id,
            )
        except ValueError as exc:
            return {"ok": False, "status_code": 422, "error_code": "INVALID_BILL", "detail": str(exc)}
        if store is None and (res := _http_call("POST", "/api/v1/il/bills/ingest", body=req.model_dump(mode="json"))) is not None:
            return {**res[1], "status_code": res[0]} if res[0] >= 400 else res[1]
        try:
            out = active_store.ingest(req)
        except ValueError as exc:
            return {"ok": False, "status_code": 422, "error_code": "INVALID_BILL", "detail": str(exc)}
        out.pop("events", None)
        return out

    if act == "draft_dispute":
        if not bill_id.strip():
            return {"ok": False, "status_code": 422, "error_code": "MISSING_BILL_ID"}
        req_d = ILDisputeDraftRequest(bill_id=bill_id, tenant_id=tenant_id, reason=reason)
        if store is None and (res := _http_call("POST", "/api/v1/il/bills/draft-dispute", body=req_d.model_dump(mode="json"))) is not None:
            return {**res[1], "status_code": res[0]} if res[0] >= 400 else res[1]
        try:
            return active_store.draft_dispute(req_d).model_dump(mode="json")
        except BillNotFoundError as exc:
            return {"ok": False, "status_code": 404, "error_code": "BILL_NOT_FOUND", "detail": str(exc)}

    return {"ok": False, "status_code": 400, "error_code": "INVALID_ACTION", "action": act}
