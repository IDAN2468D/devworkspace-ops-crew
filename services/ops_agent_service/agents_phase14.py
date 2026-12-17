"""Phase 14 Specialist Agents central builder & bilingual routing keywords."""

from __future__ import annotations

from collections.abc import Callable

from agno.agent import Agent
from agno.models.google import Gemini

from services.ops_agent_service.config import get_ops_settings
from services.ops_agent_service.mcp_connectors import MCPToolBundle

PHASE14_DOMAIN_KEYWORDS: dict[str, tuple[str, ...]] = {
    "sre_security": (
        " qa ", "playwright", "e2e", "smoke", " dba ", "alembic", "sql",
        "migration", "query plan", "explain", "index",
        "בדיקות קצה", "בדיקת קצה", "מיגרציה", "אינדקס", "מסד נתונים",
    ),
    "governance": (
        " qa ", "playwright", "e2e", " dba ", "alembic", "migration",
        "eval", "hitl", "prompt quality", "regression",
        "בדיקות קצה", "מיגרציה", "איכות פרומפטים", "דחיות", "פרומפט",
    ),
    "personal": (
        "fitness", "wellness", "readiness", "hrv", "strava", "garmin",
        "כושר", "שינה", "אימון", "מוכנות",
    ),
    "lifestyle": (
        "fitness", "wellness", "readiness", "hrv",
        "כושר", "שינה", "מוכנות",
    ),
}


def _is_phase14_enabled(enabled: bool | None) -> bool:
    return get_ops_settings().phase14_agents_enabled if enabled is None else enabled


def build_phase14_agents(
    make_model: Callable[[], Gemini],
    mcp_bundle: MCPToolBundle,
    *,
    enabled: bool | None = None,
) -> dict[str, Agent]:
    """Build all 4 Phase 14 specialist agents keyed by logical role."""
    if not _is_phase14_enabled(enabled):
        return {}

    from services.ops_agent_service.agents_dba import build_dba_guardian_agent
    from services.ops_agent_service.agents_eval_quality import build_eval_quality_agent
    from services.ops_agent_service.agents_fitness import build_fitness_wellness_agent
    from services.ops_agent_service.agents_qa import build_qa_e2e_agent

    return {
        "qa_e2e": build_qa_e2e_agent(make_model(), mcp_bundle),
        "dba_guardian": build_dba_guardian_agent(make_model(), mcp_bundle),
        "fitness_wellness": build_fitness_wellness_agent(make_model(), mcp_bundle),
        "eval_quality": build_eval_quality_agent(make_model()),
    }


def build_phase14_domain_agents(
    domain: str,
    make_model: Callable[[], Gemini],
    mcp_bundle: MCPToolBundle,
    *,
    enabled: bool | None = None,
) -> list[Agent]:
    """Build only the Phase 14 specialist agents relevant to a single OpsSupervisor domain."""
    if not _is_phase14_enabled(enabled):
        return []

    if domain == "sre_security":
        from services.ops_agent_service.agents_dba import build_dba_guardian_agent
        from services.ops_agent_service.agents_qa import build_qa_e2e_agent

        return [
            build_qa_e2e_agent(make_model(), mcp_bundle),
            build_dba_guardian_agent(make_model(), mcp_bundle),
        ]
    if domain == "governance":
        from services.ops_agent_service.agents_dba import build_dba_guardian_agent
        from services.ops_agent_service.agents_eval_quality import build_eval_quality_agent
        from services.ops_agent_service.agents_qa import build_qa_e2e_agent

        return [
            build_qa_e2e_agent(make_model(), mcp_bundle),
            build_dba_guardian_agent(make_model(), mcp_bundle),
            build_eval_quality_agent(make_model()),
        ]
    if domain in ("personal", "lifestyle"):
        from services.ops_agent_service.agents_fitness import build_fitness_wellness_agent

        return [build_fitness_wellness_agent(make_model(), mcp_bundle)]
    return []
