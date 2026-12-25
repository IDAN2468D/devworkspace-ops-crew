"""Phase 35A/35B/35D/35E domain router helper for Agents #40-#43."""

from __future__ import annotations

from collections.abc import Callable

from agno.agent import Agent
from agno.models.google import Gemini

from services.ops_agent_service.agents_meeting_autopilot import (
    MEETING_DOMAIN_KEYWORDS,
    build_meeting_domain_agents,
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
}


def build_phase35_domain_agents(domain: str, make_model: Callable[[], Gemini]) -> list[Agent]:
    """Return Phase 35 specialist agents (#40-#43) matching the selected domain."""
    return [
        *build_subscriptions_domain_agents(domain, make_model),
        *build_travel_tlv_domain_agents(domain, make_model),
        *build_vehicle_ops_domain_agents(domain, make_model),
        *build_meeting_domain_agents(domain, make_model),
    ]


__all__ = ["PHASE35_DOMAIN_KEYWORDS", "build_phase35_domain_agents"]
