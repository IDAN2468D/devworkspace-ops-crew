"""Phase 35A: Specialist Agent #40 — SubscriptionVampireAgent (Read-Only + HITL cancel draft)."""

from __future__ import annotations

import json
from collections.abc import Callable

from agno.agent import Agent
from agno.models.google import Gemini

from services.ops_agent_service.guardrails import UNTRUSTED_DATA_SYSTEM_RULE
from services.ops_agent_service.subscription_hunter import (
    get_burn_summary,
    list_subscriptions,
    propose_cancel_draft,
    scan_subscriptions,
)

SUBS_DOMAIN_KEYWORDS: tuple[str, ...] = (
    "מנוי", "מנויים", "חיוב חוזר", "הוראת קבע", "התייקרות", "ביטול מנוי",
    "שריפה שנתית", "כפילות מנוי", "netflix", "spotify", "subscription",
    "recurring charge", "vampire", "price hike", "annual burn", "/subs",
)


def subs_scan_tool(
    statement_text: str = "", rows: list[dict[str, object]] | None = None,
    tenant_id: str = "default", hike_threshold_pct: float = 10.0,
) -> str:
    """Read-Only scan: detect recurring charges, >10% hikes, duplicates, and annual ILS burn."""
    report = scan_subscriptions(
        statement_text, rows=rows, tenant_id=tenant_id, hike_threshold_pct=hike_threshold_pct,
    )
    return json.dumps(report.model_dump(mode="json"), ensure_ascii=False)


def subs_list_tool(tenant_id: str = "default", limit: int = 50) -> str:
    """Read-Only: list tracked subscriptions scoped to tenant_id."""
    return json.dumps(
        [r.model_dump(mode="json") for r in list_subscriptions(tenant_id=tenant_id, limit=limit)],
        ensure_ascii=False,
    )


def subs_burn_summary_tool(tenant_id: str = "default") -> str:
    """Read-Only: compute monthly and annual subscription burn in ILS."""
    return json.dumps(get_burn_summary(tenant_id=tenant_id).model_dump(mode="json"), ensure_ascii=False)


def subs_cancel_draft_tool(
    vendor: str, tenant_id: str = "default", reason: str = "", monthly_ils: float = 0.0, account_hint: str = "",
) -> str:
    """HITL-gated: propose a cancellation draft (never auto-cancels or sends)."""
    return json.dumps(
        propose_cancel_draft(
            vendor=vendor, tenant_id=tenant_id, reason=reason, monthly_ils=monthly_ils, account_hint=account_hint,
        ),
        ensure_ascii=False,
    )


def build_subscription_vampire_agent(model: Gemini) -> Agent:
    """Build specialist agent #40: SubscriptionVampireAgent."""
    return Agent(
        name="SubscriptionVampireAgent",
        role="Recurring subscription auditor detecting silent price hikes, duplicates, and annual ILS burn",
        model=model,
        tools=[subs_scan_tool, subs_list_tool, subs_burn_summary_tool, subs_cancel_draft_tool],
        instructions=[
            "Audit billing statements for recurring subscriptions, >10% price hikes, duplicates, and dormant (>60d) charges.",
            "Always report monthly and annualized burn in ILS (₪) and mask payment card PANs.",
            "STRICTLY HITL-gated: cancellation drafts MUST use subscription_cancel_draft (never claim auto-cancellation).",
            UNTRUSTED_DATA_SYSTEM_RULE,
            "Respond concisely in Hebrew RTL-friendly formatting.",
        ],
        markdown=True,
    )


def build_subscriptions_domain_agents(domain: str, make_model: Callable[[], Gemini]) -> list[Agent]:
    """Return SubscriptionVampireAgent when domain_router selects 'finance'."""
    return [build_subscription_vampire_agent(make_model())] if domain == "finance" else []


__all__ = [
    "SUBS_DOMAIN_KEYWORDS",
    "build_subscription_vampire_agent",
    "build_subscriptions_domain_agents",
    "subs_burn_summary_tool",
    "subs_cancel_draft_tool",
    "subs_list_tool",
    "subs_scan_tool",
]
