"""Phase 35A–43 domain router helper for Agents #40–#50."""

from __future__ import annotations

from collections.abc import Callable

from agno.agent import Agent
from agno.models.google import Gemini

from services.ops_agent_service.agents_browser_use import (
    BROWSER_OPS_DOMAIN_KEYWORDS,
    build_browser_domain_agents,
)
from services.ops_agent_service.agents_crm_ops import (
    CRM_OPS_DOMAIN_KEYWORDS,
    build_crm_domain_agents,
)
from services.ops_agent_service.agents_il_bills import (
    IL_BILLS_DOMAIN_KEYWORDS,
    build_il_bills_domain_agents,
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
from services.ops_agent_service.agents_pc_autopilot import (
    PC_AUTOPILOT_DOMAIN_KEYWORDS,
    build_pc_autopilot_domain_agents,
)
from services.ops_agent_service.agents_second_brain import (
    SECOND_BRAIN_DOMAIN_KEYWORDS,
    build_second_brain_domain_agents,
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
}


def build_phase35_domain_agents(domain: str, make_model: Callable[[], Gemini]) -> list[Agent]:
    """Return Phase 35-43 specialist agents (#40-#50) matching the selected domain."""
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
    ]


__all__ = ["PHASE35_DOMAIN_KEYWORDS", "build_phase35_domain_agents"]
