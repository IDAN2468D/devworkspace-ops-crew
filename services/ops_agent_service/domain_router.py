"""Two-stage bilingual domain router for OpsSupervisor and APEV planning."""

from __future__ import annotations

from collections.abc import Callable
from typing import Literal

from agno.agent import Agent
from agno.models.google import Gemini

from services.ops_agent_service import domain_router_phase35 as _dr35
from services.ops_agent_service.agents_business import build_business_agents
from services.ops_agent_service.agents_career import (
    CAREER_DOMAIN_KEYWORDS,
    build_career_domain_agents,
)
from services.ops_agent_service.agents_contract import (
    CONTRACT_DOMAIN_KEYWORDS,
    build_contract_domain_agents,
)
from services.ops_agent_service.agents_core import build_core_agents
from services.ops_agent_service.agents_creative_sales import build_creative_sales_agents
from services.ops_agent_service.agents_deals_il import (
    DEALS_IL_DOMAIN_KEYWORDS,
    build_deals_il_domain_agents,
)
from services.ops_agent_service.agents_documents import (
    DOCUMENTS_DOMAIN_KEYWORDS,
    build_documents_domain_agents,
)
from services.ops_agent_service.agents_finance_markets import build_finance_markets_agents
from services.ops_agent_service.agents_governance import build_governance_agents
from services.ops_agent_service.agents_israel_lifeops import (
    ISRAEL_LIFEOPS_DOMAIN_KEYWORDS,
    build_israel_lifeops_domain_agents,
)
from services.ops_agent_service.agents_lifestyle import build_lifestyle_agents
from services.ops_agent_service.agents_pc_ops import (
    PC_OPS_DOMAIN_KEYWORDS,
    build_pc_ops_domain_agents,
)
from services.ops_agent_service.agents_personal import build_personal_agents
from services.ops_agent_service.agents_phase14 import (
    PHASE14_DOMAIN_KEYWORDS,
    build_phase14_domain_agents,
)
from services.ops_agent_service.agents_security import (
    build_appsec_triage_agent,
    build_falsifier_agent,
)
from services.ops_agent_service.agents_sre import build_incident_sre_agent
from services.ops_agent_service.mcp_connectors import MCPToolBundle

AgentDomain = Literal[
    "core", "sre_security", "governance", "personal", "business_sales", "lifestyle", "finance", "pc_ops", "documents", "israel_lifeops", "browser_ops", "k8s_ops", "crm_ops", "mcp_broker", "il_bills_ops", "second_brain",
]
DOMAIN_ORDER: tuple[AgentDomain, ...] = (
    "core", "sre_security", "governance", "personal", "business_sales", "lifestyle", "finance", "pc_ops", "documents", "israel_lifeops", "browser_ops", "k8s_ops", "crm_ops", "mcp_broker", "il_bills_ops", "second_brain",
)
_CROSS_CUTTING_KEYWORDS: tuple[str, ...] = (
    "morning brief", "בריף בוקר", "סריקה רוחבית", "full scan", "daily brief", "סיכום בוקר",
)

DOMAIN_KEYWORDS: dict[AgentDomain, tuple[str, ...]] = {
    "core": (
        "gmail", "email", "mail", "draft", "inbox", "drive", "spec", "docs",
        "calendar", "meeting", "event", "github", "pull request", " pr ", "pr#", "issue",
        "code review", "linear", "repo",
        "מייל", "דוא\"ל", "טיוטה", "יומן", "פגישה", "דרייב", "קוד", "גיטהאב",
        "מסמך", "קובץ",
    ),
    "sre_security": (
        "sre", "incident", "outage", "alert", "dlq", "latency", "crash", "sentry",
        "docker", "cve", "vulnerability", "security", "appsec", "exploit", "pentest",
        "falsifier", "500", "503", "timeout", "postmortem", "blast radius",
        "תקלה", "אירוע", "התראה", "אבטחה", "פגיעות", "שגיאה", "נפילה", "זליגה",
    ),
    "governance": (
        "release", "deploy", "canary", "readiness", "governance", "compliance",
        "audit", "rollback", "sla", "policy", "gate", "signoff",
        "שחרור", "פריסה", "גרסה", "ביקורת", "רגולציה", "מדיניות", "מוכנות",
    ),
    "personal": (
        "todoist", "notion", "slack", "study", "learn", "errands", "smart home",
        "homeassistant", "briefing", "chief of staff", "habit", "task", "reminder",
        "rss", "youtube", "transcript",
        "משימות", "משימה", "תזכורת", "בית חכם", "למידה", "לימודים", "בריף",
        "בוקר", "אישי", "לו\"ז", "תמלול", *CAREER_DOMAIN_KEYWORDS,
    ),
    "business_sales": (
        "crm", "lead", "deal", "sales", "hubspot", "airtable", "invoice", "receipt",
        "stripe", "canva", "figma", "design", "brand", "zapier", "market research",
        "proposal", "client", "campaign", "social",
        "ליד", "מכירות", "חשבונית", "קבלה", "עיצוב", "מותג", "קנבה", "פיגמה",
        "שיווק", "לקוח", "עסקה",
    ),
    "lifestyle": (
        "weather", "commute", "traffic", "airbnb", "vacation", "hotel", "flight",
        "travel", "spotify", "music", "playlist", "mood", "focus", "strava",
        "garmin", "workout", "rain", "temperature",
        "מזג אוויר", "פקקים", "נסיעה", "חופשה", "מלון", "טיסה", "מוזיקה",
        "פלייליסט", "ספורט", "אימון", "גשם", "טמפרטורה",
    ),
    "finance": (
        "stock", "stocks", "portfolio", "market", "ticker", "tiingo", "usd", "ils",
        "btc", "crypto", "cashflow", "budget", "expense", "variance", "coupler",
        "nvda", "msft", "nasdaq", "dividend",
        "מניה", "מניות", "תיק", "שוק ההון", "דולר", "שקל", "תקציב", "הוצאות",
        "תזרים", "פיננסים", "השקעות", "שער",
    ),
    "pc_ops": PC_OPS_DOMAIN_KEYWORDS,
    "documents": (*DOCUMENTS_DOMAIN_KEYWORDS, *CONTRACT_DOMAIN_KEYWORDS),
    "israel_lifeops": (*ISRAEL_LIFEOPS_DOMAIN_KEYWORDS, *DEALS_IL_DOMAIN_KEYWORDS),
    "browser_ops": _dr35.PHASE35_DOMAIN_KEYWORDS["browser_ops"], "k8s_ops": _dr35.PHASE35_DOMAIN_KEYWORDS["k8s_ops"],
    "crm_ops": _dr35.PHASE35_DOMAIN_KEYWORDS["crm_ops"], "mcp_broker": _dr35.PHASE35_DOMAIN_KEYWORDS["mcp_broker"], "il_bills_ops": _dr35.PHASE35_DOMAIN_KEYWORDS["il_bills_ops"], "second_brain": _dr35.PHASE35_DOMAIN_KEYWORDS["second_brain"],
}


def _score_domain(lowered: str, keywords: tuple[str, ...]) -> int:
    return sum(2 if " " in kw else 1 for kw in keywords if kw in lowered)


def classify_domains(prompt: str, *, max_domains: int = 2) -> list[AgentDomain]:
    """Classify a bilingual HE/EN prompt into the top relevant OpsSupervisor domains."""
    limit = max(1, max_domains)
    lowered = f" {(prompt or '').strip().lower()} "
    if not lowered.strip():
        return ["core"]

    scores: dict[AgentDomain, int] = {
        domain: _score_domain(
            lowered,
            (*DOMAIN_KEYWORDS[domain], *PHASE14_DOMAIN_KEYWORDS.get(domain, ()), *_dr35.PHASE35_DOMAIN_KEYWORDS.get(domain, ())),
        )
        for domain in DOMAIN_ORDER
    }

    if any(kw in lowered for kw in _CROSS_CUTTING_KEYWORDS):
        scores["core"] += 4
        scores["personal"] += 4

    ranked = [
        domain
        for domain in sorted(
            DOMAIN_ORDER,
            key=lambda d: (-scores[d], DOMAIN_ORDER.index(d)),
        )
        if scores[domain] > 0
    ]
    if not ranked:
        return ["core"]
    return ranked[:limit]


def build_domain_members(
    domains: list[AgentDomain],
    mcp_bundle: MCPToolBundle,
    make_model: Callable[[], Gemini],
) -> list[Agent]:
    """Build deduplicated Agno Agents strictly for the requested domains."""
    selected_domains: list[AgentDomain] = domains or ["core"]
    members: list[Agent] = []
    seen_names: set[str] = set()

    def _add(agents: list[Agent]) -> None:
        for agent in agents:
            if agent.name not in seen_names:
                seen_names.add(agent.name)
                members.append(agent)

    for domain in selected_domains:
        if domain == "core":
            _add(build_core_agents(mcp_bundle, make_model))
        elif domain == "sre_security":
            _add([
                build_incident_sre_agent(make_model(), mcp_bundle),
                build_appsec_triage_agent(make_model()),
                build_falsifier_agent(make_model()),
            ])
        elif domain == "governance":
            _add(build_governance_agents(make_model()))
        elif domain == "personal":
            _add(build_personal_agents(make_model(), mcp_bundle))
        elif domain == "business_sales":
            _add(build_business_agents(make_model(), mcp_bundle))
            _add(build_creative_sales_agents(make_model(), mcp_bundle))
        elif domain == "lifestyle":
            _add(build_lifestyle_agents(make_model(), mcp_bundle))
        elif domain == "finance":
            _add(build_finance_markets_agents(make_model(), mcp_bundle))
        _add(build_pc_ops_domain_agents(domain, make_model))
        _add(build_documents_domain_agents(domain, make_model))
        _add(build_israel_lifeops_domain_agents(domain, make_model))
        _add(build_deals_il_domain_agents(domain, make_model))
        _add(build_contract_domain_agents(domain, make_model))
        _add(build_career_domain_agents(domain, make_model))
        _add(build_phase14_domain_agents(domain, make_model, mcp_bundle))
        _add(_dr35.build_phase35_domain_agents(domain, make_model))

    return members
