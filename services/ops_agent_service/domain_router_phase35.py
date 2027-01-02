"""Phase 35A–48A domain router helper for Agents #40–#52."""

from __future__ import annotations

from collections.abc import Callable

from agno.agent import Agent
from agno.models.google import Gemini

from services.ops_agent_service.agents_browser_use import (
    BROWSER_OPS_DOMAIN_KEYWORDS,
    build_browser_domain_agents,
)
from services.ops_agent_service.agents_career import (
    CAREER_DOMAIN_KEYWORDS,
    build_career_domain_agents,
)
from services.ops_agent_service.agents_contract import (
    CONTRACT_DOMAIN_KEYWORDS,
    build_contract_domain_agents,
)
from services.ops_agent_service.agents_crm_ops import (
    CRM_OPS_DOMAIN_KEYWORDS,
    build_crm_domain_agents,
)
from services.ops_agent_service.agents_deals_il import (
    DEALS_IL_DOMAIN_KEYWORDS,
    build_deals_il_domain_agents,
)
from services.ops_agent_service.agents_documents import (
    DOCUMENTS_DOMAIN_KEYWORDS,
    build_documents_domain_agents,
)
from services.ops_agent_service.agents_il_bills import (
    IL_BILLS_DOMAIN_KEYWORDS,
    build_il_bills_domain_agents,
)
from services.ops_agent_service.agents_israel_lifeops import (
    ISRAEL_LIFEOPS_DOMAIN_KEYWORDS,
    build_israel_lifeops_domain_agents,
)
from services.ops_agent_service.agents_k8s_ops import (
    K8S_OPS_DOMAIN_KEYWORDS,
    build_k8s_domain_agents,
)
from services.ops_agent_service.agents_mcp_broker import (
    MCP_BROKER_DOMAIN_KEYWORDS,
    build_mcp_broker_domain_agents,
)
from services.ops_agent_service.agents_meeting_autopilot import (
    MEETING_DOMAIN_KEYWORDS,
    build_meeting_domain_agents,
)
from services.ops_agent_service.agents_oref_suite import (
    OREF_SUITE_DOMAIN_KEYWORDS,
    build_oref_suite_domain_agents,
)
from services.ops_agent_service.agents_pc_autopilot import (
    PC_AUTOPILOT_DOMAIN_KEYWORDS,
    build_pc_autopilot_domain_agents,
)
from services.ops_agent_service.agents_pc_ops import (
    PC_OPS_DOMAIN_KEYWORDS,
    build_pc_ops_domain_agents,
)
from services.ops_agent_service.agents_second_brain import (
    SECOND_BRAIN_DOMAIN_KEYWORDS,
    build_second_brain_domain_agents,
)
from services.ops_agent_service.agents_slo_ops import (
    SLO_OPS_DOMAIN_KEYWORDS,
    build_slo_domain_agents,
)
from services.ops_agent_service.agents_subscriptions import (
    SUBS_DOMAIN_KEYWORDS,
    build_subscriptions_domain_agents,
)
from services.ops_agent_service.agents_travel_tlv import (
    TRAVEL_TLV_DOMAIN_KEYWORDS,
    build_travel_tlv_domain_agents,
)
from services.ops_agent_service.agents_vehicle_ops import (
    VEHICLE_OPS_DOMAIN_KEYWORDS,
    build_vehicle_ops_domain_agents,
)

PHASE35_DOMAIN_KEYWORDS: dict[str, tuple[str, ...]] = {
    "finance": SUBS_DOMAIN_KEYWORDS,
    "lifestyle": TRAVEL_TLV_DOMAIN_KEYWORDS,
    "israel_lifeops": (*TRAVEL_TLV_DOMAIN_KEYWORDS, *VEHICLE_OPS_DOMAIN_KEYWORDS),
    "core": MEETING_DOMAIN_KEYWORDS,
    "pc_ops": PC_AUTOPILOT_DOMAIN_KEYWORDS,
    "browser_ops": BROWSER_OPS_DOMAIN_KEYWORDS,
    "k8s_ops": K8S_OPS_DOMAIN_KEYWORDS,
    "crm_ops": CRM_OPS_DOMAIN_KEYWORDS,
    "mcp_broker": MCP_BROKER_DOMAIN_KEYWORDS,
    "il_bills_ops": IL_BILLS_DOMAIN_KEYWORDS,
    "second_brain": SECOND_BRAIN_DOMAIN_KEYWORDS,
    "sre_slo_ops": SLO_OPS_DOMAIN_KEYWORDS,
    "oref_emergency_suite": OREF_SUITE_DOMAIN_KEYWORDS,
}


EXTENSION_DOMAIN_KEYWORDS: dict[str, tuple[str, ...]] = {
    "career": CAREER_DOMAIN_KEYWORDS,
    "pc_ops": PC_OPS_DOMAIN_KEYWORDS,
    "documents": (*DOCUMENTS_DOMAIN_KEYWORDS, *CONTRACT_DOMAIN_KEYWORDS),
    "israel_lifeops": (*ISRAEL_LIFEOPS_DOMAIN_KEYWORDS, *DEALS_IL_DOMAIN_KEYWORDS),
}


def build_extension_domain_agents(domain: str, make_model: Callable[[], Gemini]) -> list[Agent]:
    """Return Phase 18-34 specialist domain agents matching the selected domain."""
    return [
        *build_pc_ops_domain_agents(domain, make_model),
        *build_documents_domain_agents(domain, make_model),
        *build_israel_lifeops_domain_agents(domain, make_model),
        *build_deals_il_domain_agents(domain, make_model),
        *build_contract_domain_agents(domain, make_model),
        *build_career_domain_agents(domain, make_model),
    ]


def build_phase35_domain_agents(domain: str, make_model: Callable[[], Gemini]) -> list[Agent]:
    """Return Phase 35-48A specialist agents (#40-#52) matching the selected domain."""
    return [
        *build_subscriptions_domain_agents(domain, make_model),
        *build_travel_tlv_domain_agents(domain, make_model),
        *build_vehicle_ops_domain_agents(domain, make_model),
        *build_meeting_domain_agents(domain, make_model),
        *build_pc_autopilot_domain_agents(domain, make_model),
        *build_browser_domain_agents(domain, make_model),
        *build_k8s_domain_agents(domain, make_model),
        *build_crm_domain_agents(domain, make_model),
        *build_mcp_broker_domain_agents(domain, make_model),
        *build_il_bills_domain_agents(domain, make_model),
        *build_second_brain_domain_agents(domain, make_model),
        *build_slo_domain_agents(domain, make_model),
        *build_oref_suite_domain_agents(domain, make_model),
    ]


__all__ = [
    "EXTENSION_DOMAIN_KEYWORDS",
    "PHASE35_DOMAIN_KEYWORDS",
    "build_extension_domain_agents",
    "build_phase35_domain_agents",
]
