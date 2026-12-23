"""MCP Gateway tool #64: memory_conflict_review (list Read-Only, forget admin-only)."""

from __future__ import annotations

from typing import Any

from services.memory_consolidation_service.conflict_inbox import DEFAULT_CONFLICT_INBOX
from shared.schemas_memory_conflicts import ConflictDecision


def memory_conflict_review(
    action: str = "list",
    tenant_id: str = "default",
    conflict_id: str = "",
    decision: ConflictDecision = "keep_new",
    role: str = "operator",
    include_resolved: bool = False,
) -> dict[str, Any]:
    """List tenant-scoped memory conflicts or resolve a conflict (MCP #64)."""
    act = (action or "list").strip().lower()
    if act == "list":
        return DEFAULT_CONFLICT_INBOX.list_conflicts(
            tenant_id=tenant_id, include_resolved=include_resolved,
        ).model_dump(mode="json")
    if act == "resolve":
        if not conflict_id.strip():
            return {"ok": False, "status_code": 422, "error_code": "MISSING_CONFLICT_ID"}
        item, err = DEFAULT_CONFLICT_INBOX.resolve_conflict(
            conflict_id.strip(),
            decision=decision,
            tenant_id=tenant_id,
            role=role,
            requested_by="mcp_client",
        )
        if err is not None or item is None:
            code = 403 if (err or "").startswith("FORBIDDEN") else 404
            return {"ok": False, "status_code": code, "error_code": err or "NOT_FOUND"}
        return {"ok": True, "conflict": item.model_dump(mode="json")}
    return {"ok": False, "status_code": 400, "error_code": "INVALID_ACTION", "action": act}
