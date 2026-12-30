"""Phase 42 MCP tool spec: #88 il_gov_bills_ops (87 -> 88) + strict tenant tool set."""

from typing import Any

from services.mcp_server_service.tools_il_bills import (
    IL_BILLS_ADMIN_ROLES,
    IL_BILLS_ALLOWED_ACTIONS,
    IL_BILLS_WRITE_ROLES,
    PHASE42_STRICT_TENANT_TOOLS,
    il_gov_bills_ops,
)

_ALL_ROLES: tuple[str, ...] = ("viewer", "operator", "developer", "admin")

PHASE42_TOOL_SPECS: dict[str, dict[str, Any]] = {
    "il_gov_bills_ops": {
        "fn": il_gov_bills_ops,
        "description": (
            "Israeli Bureaucracy, Bills & Appeals Ops (#88, Agent #49): 100% free local SQLite "
            "parsing (MAX_DOC_BYTES=32768, 413 IL_BILL_DOC_TOO_LARGE), PII redaction "
            "([REDACTED_IL_ID]/[REDACTED_CARD]/[REDACTED_BANK_ACCOUNT]), <untrusted_data source=\"il_bill_doc\"> "
            "wrapping, anomaly spike (>=25%) & duplicate detection, tiered renewals (30/14/3 days), "
            "Hebrew appeal letter drafts with non-legal-advice disclaimer, hard block on payments "
            "(403 IL_BILL_PAYMENT_FORBIDDEN), and HITL v2 gated proposals (save MEDIUM operator+, "
            "send CRITICAL admin-only allow_auto_approve=False ttl=600)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": sorted(IL_BILLS_ALLOWED_ACTIONS), "default": "summary"},
                "doc_text": {"type": "string", "default": "", "maxLength": 32768},
                "bill_id": {"type": "string", "default": "", "maxLength": 128},
                "provider": {"type": "string", "default": "", "maxLength": 128},
                "category": {"type": "string", "default": "other", "maxLength": 64},
                "amount": {"type": "number", "minimum": 0},
                "currency": {"type": "string", "default": "ILS", "maxLength": 8},
                "due_date": {"type": "string", "maxLength": 32},
                "reference_number": {"type": "string", "default": "", "maxLength": 64},
                "historical_amounts": {"type": "array", "items": {"type": "number"}, "default": []},
                "records": {"type": "array", "items": {"type": "object"}, "default": []},
                "appeal_reason": {"type": "string", "default": "", "maxLength": 2000},
                "tenant_id": {"type": "string", "default": "default", "maxLength": 128},
            },
            "required": ["action"],
        },
        "required_roles": _ALL_ROLES,
    },
}


def check_phase42_tool_role(role: str, tool_name: str, arguments: dict[str, Any] | None = None) -> bool:
    """Enforce operation-level RBAC for Phase 42 MCP tool il_gov_bills_ops."""
    if tool_name != "il_gov_bills_ops":
        return True
    normalized = (role or "viewer").strip().lower()
    act = str((arguments or {}).get("action") or "summary").strip().lower()
    if act == "send":
        return normalized in IL_BILLS_ADMIN_ROLES
    if act == "save":
        return normalized in IL_BILLS_WRITE_ROLES
    return True


__all__ = ["PHASE42_STRICT_TENANT_TOOLS", "PHASE42_TOOL_SPECS", "check_phase42_tool_role"]
