"""Tests for Phase 13 Upgrade 2: Two-Stage Domain Router for OpsSupervisor."""

from __future__ import annotations

from types import SimpleNamespace

from agno.models.google import Gemini

from services.ops_agent_service.agents import build_ops_supervisor
from services.ops_agent_service.agents_phase14 import build_phase14_agents
from services.ops_agent_service.config import get_ops_settings
from services.ops_agent_service.domain_router import (
    build_domain_members,
    classify_domains,
)
from services.ops_agent_service.mcp_connectors import MCPToolBundle
from services.ops_agent_service.routers.ops_run import _resolve_runner


def test_classify_domains_english_and_hebrew() -> None:
    assert "sre_security" in classify_domains("Investigate 503 outage incident and CVE alert")
    assert "governance" in classify_domains("Check release readiness and canary deploy gate")
    assert "finance" in classify_domains("בדוק מניות בתיק ושער דולר שקל")
    assert "lifestyle" in classify_domains("מה מזג האוויר היום ופקקים לנסיעה?")
    assert "business_sales" in classify_domains("Update HubSpot CRM deal and Canva brand design")
    assert "core" in classify_domains("שלח טיוטה במייל ובדוק פגישות ביומן")


def test_classify_domains_cross_cutting_morning_brief() -> None:
    he_domains = classify_domains("תן לי בריף בוקר מלא")
    en_domains = classify_domains("Generate my morning brief")
    assert set(he_domains) == {"core", "personal"}
    assert set(en_domains) == {"core", "personal"}


def test_classify_domains_fallback_and_max_domains() -> None:
    assert classify_domains("") == ["core"]
    assert classify_domains("unrecognized gibberish xyzzy") == ["core"]
    assert len(classify_domains("Check Gmail, CVE incident, release deploy, and stock portfolio", max_domains=2)) == 2
    assert len(classify_domains("בריף בוקר", max_domains=1)) == 1


def test_build_domain_members_deduplicated_and_reduced() -> None:
    bundle = MCPToolBundle()

    def _make_model() -> Gemini:
        return Gemini(id="gemini-3.5-flash-lite", api_key=None)

    sre_members = build_domain_members(["sre_security", "sre_security"], bundle, _make_model)
    names = [agent.name for agent in sre_members]
    assert len(names) == len(set(names))
    assert "IncidentSREAgent" in names
    assert "AppSecTriageAgent" in names
    assert "QAPlaywrightAndE2EAgent" in names
    assert "DatabaseAndMigrationGuardianAgent" in names
    assert len(names) == 5

    fin_core_members = build_domain_members(["core", "finance"], bundle, _make_model)
    assert 5 <= len(fin_core_members) <= 9


def test_build_ops_supervisor_domain_routed_vs_legacy_flags() -> None:
    bundle = MCPToolBundle()

    full_team = build_ops_supervisor(
        bundle,
        include_phase7_agents=True,
        include_phase8_agents=True,
        include_phase9_agents=True,
    )
    routed_team = build_ops_supervisor(bundle, prompt="בדוק תקלה ב-DLQ ופגיעות CVE")
    assert len(routed_team.members) < len(full_team.members)
    assert len(routed_team.members) <= 8
    routed_names = {m.name for m in routed_team.members}
    assert "IncidentSREAgent" in routed_names
    assert "AppSecTriageAgent" in routed_names

    # Backward compat: prompt=None preserves original 5 core agents
    legacy_core = build_ops_supervisor(bundle)
    assert len(legacy_core.members) == 5

    # Backward compat: explicit phase flag overrides domain routing even when prompt is set
    explicit_team = build_ops_supervisor(
        bundle,
        prompt="בדוק מניות",
        include_phase7_agents=True,
        include_phase8_agents=False,
        include_phase9_agents=False,
    )
    explicit_names = {m.name for m in explicit_team.members}
    assert "GmailTriageAgent" in explicit_names
    assert "IncidentSREAgent" in explicit_names
    assert "MarketAndPortfolioWatcherAgent" not in explicit_names


def test_ops_run_resolve_runner_passes_prompt_to_supervisor() -> None:
    bundle = MCPToolBundle()
    base_sup = build_ops_supervisor(bundle)
    captured: list[str | None] = []

    def _spy_sup(b: MCPToolBundle, *, prompt: str | None = None):
        captured.append(prompt)
        return build_ops_supervisor(b, prompt=prompt)

    fake_ops_main = SimpleNamespace(
        state={"supervisor": base_sup, "mcp_bundle": bundle},
        settings=get_ops_settings(),
        build_ops_supervisor=_spy_sup,
    )
    resolved = _resolve_runner(fake_ops_main, use_fast=False, prompt="בדוק שער דולר ומניות")
    assert captured == ["בדוק שער דולר ומניות"]
    assert any(m.name == "MarketAndPortfolioWatcherAgent" for m in resolved.members)


def test_phase14_bilingual_keyword_routing() -> None:
    assert "sre_security" in classify_domains("Run Playwright E2E smoke test and QA check")
    assert "sre_security" in classify_domains("תריץ בדיקות קצה QA על השירות")
    assert "sre_security" in classify_domains("Audit Alembic SQL migration and index safety")
    assert "sre_security" in classify_domains("בדוק מיגרציה ואינדקס במסד נתונים")
    assert "governance" in classify_domains("Analyze HITL rejections and eval prompt quality")
    assert "governance" in classify_domains("נתח דחיות HITL ואיכות פרומפטים")
    assert "personal" in classify_domains("בדוק כושר, שינה ב-Garmin ואימון Strava למוכנות")
    assert "personal" in classify_domains("Check Strava workout and Garmin sleep readiness")


def test_phase14_agents_builder_and_morning_brief_wiring() -> None:
    settings = get_ops_settings()
    assert settings.phase14_agents_enabled is True
    assert settings.qa_e2e_timeout_seconds == 15
    assert settings.dba_explain_limit == 50
    assert settings.eval_quality_lookback_hours == 24

    bundle = MCPToolBundle()

    def _make_model() -> Gemini:
        return Gemini(id="gemini-3.5-flash-lite", api_key=None)

    assert build_phase14_agents(_make_model, bundle, enabled=False) == {}
    built = build_phase14_agents(_make_model, bundle, enabled=True)
    assert set(built.keys()) == {"qa_e2e", "dba_guardian", "fitness_wellness", "eval_quality"}

    morning_team = build_ops_supervisor(bundle, prompt="תן לי בריף בוקר")
    morning_names = {m.name for m in morning_team.members}
    assert "FitnessAndWellnessCoachAgent" in morning_names

    eval_team = build_ops_supervisor(bundle, prompt="נתח דחיות HITL ואיכות פרומפטים")
    eval_names = {m.name for m in eval_team.members}
    assert "EvalAndPromptQualityAgent" in eval_names
