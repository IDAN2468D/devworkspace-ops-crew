"""Phase 34A MCP Tool #76: contract_redline_audit (Read-Only audit + HITL counter-drafts)."""

from __future__ import annotations

from typing import Any

from services.ops_agent_service.contract_analyzer import (
    LEGAL_DISCLAIMER_HE,
    audit_contract_text,
    extract_contract_deadlines,
    propose_contract_counter_draft,
)

SUPPORTED_CONTRACT_ACTIONS: frozenset[str] = frozenset({
    "audit_text",
    "extract_deadlines",
    "propose_counter_draft",
})


def contract_redline_audit(
    action: str = "audit_text",
    contract_text: str = "",
    contract_title: str = "Untitled Contract",
    clauses: list[str] | None = None,
    tenant_id: str = "default",
) -> dict[str, Any]:
    """Audit Hebrew/English contracts, extract deadlines, or propose HITL-gated counter-drafts."""
    act = (action or "").strip().lower()
    tid = (tenant_id or "default").strip() or "default"
    if act not in SUPPORTED_CONTRACT_ACTIONS:
        return {
            "ok": False,
            "status_code": 400,
            "error_code": "INVALID_ACTION",
            "supported_actions": sorted(SUPPORTED_CONTRACT_ACTIONS),
            "disclaimer": LEGAL_DISCLAIMER_HE,
        }
    if act == "audit_text":
        if not (contract_text or "").strip():
            return {
                "ok": False,
                "status_code": 400,
                "error_code": "EMPTY_CONTRACT_TEXT",
                "disclaimer": LEGAL_DISCLAIMER_HE,
            }
        report = audit_contract_text(contract_text, contract_title=contract_title, tenant_id=tid)
        return {"ok": True, **report.model_dump(mode="json")}
    if act == "extract_deadlines":
        deadlines = extract_contract_deadlines(contract_text)
        return {
            "ok": True,
            "tenant_id": tid,
            "contract_title": contract_title,
            "renewal_deadlines": deadlines,
            "read_only": True,
            "disclaimer": LEGAL_DISCLAIMER_HE,
        }
    return propose_contract_counter_draft(
        contract_title=contract_title,
        clauses=clauses,
        tenant_id=tid,
    )


__all__ = ["SUPPORTED_CONTRACT_ACTIONS", "contract_redline_audit"]
