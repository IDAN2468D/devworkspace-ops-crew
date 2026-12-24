"""MCP Gateway tool #62: receipt_budget_sync (summary Read-Only, sync idempotent)."""

from __future__ import annotations

from typing import Any

from services.document_ingestion_service.budget_sync import DEFAULT_BUDGET_STORE


def receipt_budget_sync(
    action: str = "summary",
    month: str | None = None,
    doc_sha256: str = "",
    merchant: str = "",
    total_ils: float = 0.0,
    raw_ocr_text: str = "",
    tenant_id: str = "default",
    role: str = "operator",
) -> dict[str, Any]:
    """Summarize monthly ILS budgets or sync a parsed receipt idempotently (MCP #62)."""
    act = (action or "summary").strip().lower()
    if act == "summary":
        return DEFAULT_BUDGET_STORE.summary(month=month, tenant_id=tenant_id).model_dump(mode="json")
    if act == "sync":
        if (role or "viewer").strip().lower() not in ("operator", "developer", "admin"):
            return {
                "ok": False,
                "status_code": 403,
                "error_code": "FORBIDDEN_ROLE",
                "detail": "Budget sync requires operator, developer, or admin role.",
            }
        if not doc_sha256.strip():
            return {"ok": False, "status_code": 422, "error_code": "MISSING_DOC_SHA256"}
        return DEFAULT_BUDGET_STORE.sync_receipt(
            doc_sha256=doc_sha256,
            merchant=merchant or "unknown",
            total_ils=total_ils,
            month=month,
            tenant_id=tenant_id,
            raw_ocr_text=raw_ocr_text,
        )
    return {"ok": False, "status_code": 400, "error_code": "INVALID_ACTION", "action": act}
