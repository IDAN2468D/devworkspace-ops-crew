"""Phase 34A: Specialist Agent #38 — ContractRedlineAgent (Read-Only + HITL counter-drafts)."""

from __future__ import annotations

import json
from collections.abc import Callable

from agno.agent import Agent
from agno.models.google import Gemini

from services.ops_agent_service.contract_analyzer import (
    LEGAL_DISCLAIMER_HE,
    audit_contract_text,
    extract_contract_deadlines,
    propose_contract_counter_draft,
)
from services.ops_agent_service.guardrails import UNTRUSTED_DATA_SYSTEM_RULE

CONTRACT_DOMAIN_KEYWORDS: tuple[str, ...] = (
    "חוזה", "חוזים", "הסכם שכירות", "חוזה עבודה", "קנס יציאה", "חידוש אוטומטי",
    "אי-תחרות", "פיצוי מוסכם", "סעיפים מסוכנים", "פוליסת ביטוח", "redline",
    "contract", "lease", "employment agreement", "non-compete", "auto-renewal",
    "termination fee", "liability cap", "sla terms", "/contract",
)


def contract_audit_tool(contract_text: str, contract_title: str = "Untitled Contract", tenant_id: str = "default") -> str:
    """Read-Only: audit Hebrew/English contract text for risky clauses and renewal dates."""
    report = audit_contract_text(contract_text, contract_title=contract_title, tenant_id=tenant_id)
    return json.dumps(report.model_dump(mode="json"), ensure_ascii=False)


def contract_deadlines_tool(contract_text: str) -> str:
    """Read-Only: extract advance-notice and renewal dates from contract text."""
    return json.dumps(
        {
            "read_only": True,
            "renewal_deadlines": extract_contract_deadlines(contract_text),
            "disclaimer": LEGAL_DISCLAIMER_HE,
        },
        ensure_ascii=False,
    )


def contract_counter_draft_tool(contract_title: str, clauses: list[str] | None = None, tenant_id: str = "default") -> str:
    """HITL-gated: propose a redline counter-clause draft (never auto-sends or auto-signs)."""
    return json.dumps(
        propose_contract_counter_draft(contract_title=contract_title, clauses=clauses, tenant_id=tenant_id),
        ensure_ascii=False,
    )


def build_contract_redline_agent(model: Gemini) -> Agent:
    """Build specialist agent #38: ContractRedlineAgent."""
    return Agent(
        name="ContractRedlineAgent",
        role="Bilingual contract redline analyst flagging risky clauses and drafting counter-wording",
        model=model,
        tools=[contract_audit_tool, contract_deadlines_tool, contract_counter_draft_tool],
        instructions=[
            "Audit Hebrew and English contracts (leases, employment, insurance, SaaS) for risky clauses.",
            "Report risk score (0-100), concrete counter-clause wording, and extracted renewal deadlines.",
            "STRICTLY Read-Only for outbound actions: counter-drafts MUST go through HITL (contract_counter_draft).",
            f"ALWAYS end every response with the exact disclaimer: {LEGAL_DISCLAIMER_HE}",
            UNTRUSTED_DATA_SYSTEM_RULE,
            "Respond clearly in Hebrew RTL-friendly formatting.",
        ],
        markdown=True,
    )


def build_contract_domain_agents(domain: str, make_model: Callable[[], Gemini]) -> list[Agent]:
    """Return ContractRedlineAgent when domain_router selects 'documents' or 'governance'."""
    if domain in ("documents", "governance"):
        return [build_contract_redline_agent(make_model())]
    return []


__all__ = [
    "CONTRACT_DOMAIN_KEYWORDS",
    "build_contract_domain_agents",
    "build_contract_redline_agent",
    "contract_audit_tool",
    "contract_counter_draft_tool",
    "contract_deadlines_tool",
]
