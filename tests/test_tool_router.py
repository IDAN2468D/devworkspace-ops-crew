"""Tests for Phase 13 Upgrade 1: Dynamic Tool Filter for FastOpsAgent."""

from __future__ import annotations

from types import SimpleNamespace

from services.ops_agent_service.agents import build_fast_ops_agent
from services.ops_agent_service.agents_core import search_hybrid_specs
from services.ops_agent_service.config import get_ops_settings
from services.ops_agent_service.mcp_connectors import MCPToolBundle
from services.ops_agent_service.routers.ops_run import _resolve_runner
from services.ops_agent_service.tool_router import (
    score_tool_categories,
    select_relevant_tools,
)


def _fake_mcp_tool(name: str, *, with_int_enum: bool = False) -> SimpleNamespace:
    params = (
        {"type": "object", "properties": {"limit": {"type": "integer", "enum": [1, 5, 10]}}}
        if with_int_enum
        else {"type": "object", "properties": {}}
    )
    return SimpleNamespace(name=name, functions={"run": SimpleNamespace(parameters=params)})


def test_tool_router_english_and_hebrew_scoring() -> None:
    en_scores = score_tool_categories("Check NVDA stock portfolio and USD ILS cashflow variance")
    assert en_scores["finance_markets"] > 0
    assert en_scores["finance_markets"] > en_scores["travel_health"]

    he_scores = score_tool_categories("תבדוק לי מזג אוויר ומשימות ב-Todoist לבוקר")
    assert he_scores["personal_lifeops"] > 0

    he_travel = score_tool_categories("חפש טיסות ואימון ריצה ב-Strava")
    assert he_travel["travel_health"] > 0


def test_select_relevant_tools_enforces_max_tools_and_includes_core() -> None:
    bundle = MCPToolBundle()
    bundle.finance.tiingo = _fake_mcp_tool("tiingo")
    bundle.finance.coupler = _fake_mcp_tool("coupler")

    base_tools = {
        "core": [search_hybrid_specs],
        "workspace": [lambda: "w1", lambda: "w2", lambda: "w3"],
        "github_devops": [lambda: "g1", lambda: "g2"],
        "finance_markets": [lambda: "f1", lambda: "f2", lambda: "f3", lambda: "f4", lambda: "f5"],
    }
    selected = select_relevant_tools(
        "Check NVDA stock ticker and market portfolio",
        bundle,
        base_tools,
        max_tools=5,
    )
    assert len(selected) <= 5
    assert search_hybrid_specs in selected
    assert bundle.finance.tiingo in selected or any(t in base_tools["finance_markets"] for t in selected)


def test_select_relevant_tools_fallback_on_zero_score() -> None:
    bundle = MCPToolBundle()
    ws_tool = _fake_mcp_tool("ws_tool")
    gh_tool = _fake_mcp_tool("gh_tool")
    fin_tool = _fake_mcp_tool("fin_tool")
    base_tools = {
        "core": [search_hybrid_specs],
        "workspace": [ws_tool],
        "github_devops": [gh_tool],
        "finance_markets": [fin_tool],
    }

    selected = select_relevant_tools("zzzzz qwerty xyz", bundle, base_tools, max_tools=6)
    assert search_hybrid_specs in selected
    assert ws_tool in selected
    assert gh_tool in selected
    assert fin_tool not in selected


def test_select_relevant_tools_sanitizes_mcp_gemini_schema() -> None:
    bundle = MCPToolBundle()
    tiingo_tool = _fake_mcp_tool("tiingo", with_int_enum=True)
    bundle.finance.tiingo = tiingo_tool

    selected = select_relevant_tools(
        "Check Tiingo stock prices",
        bundle,
        {"core": [search_hybrid_specs]},
        max_tools=4,
    )
    assert tiingo_tool in selected
    limit_schema = tiingo_tool.functions["run"].parameters["properties"]["limit"]
    assert limit_schema["enum"] == ["1", "5", "10"]
    assert limit_schema["type"] == "string"


def test_select_relevant_tools_optional_embedding_scorer_hook() -> None:
    bundle = MCPToolBundle()
    canva_tool = _fake_mcp_tool("canva_mcp")
    bundle.lifestyle.canva = canva_tool

    selected = select_relevant_tools(
        "ambiguous request",
        bundle,
        {"core": [search_hybrid_specs]},
        max_tools=4,
        embedding_scorer=lambda _p, cat: 5.0 if cat == "creative_social" else 0.0,
    )
    assert canva_tool in selected


def test_build_fast_ops_agent_dynamic_filter_and_legacy_compat() -> None:
    bundle = MCPToolBundle()
    bundle.finance.tiingo = _fake_mcp_tool("tiingo")
    bundle.travel_health.flights = _fake_mcp_tool("flights")
    bundle.lifestyle.canva = _fake_mcp_tool("canva")

    legacy_agent = build_fast_ops_agent(bundle)
    assert len(legacy_agent.tools) >= 22

    filtered_agent = build_fast_ops_agent(bundle, prompt="תבדוק לי מניות ותיק השקעות ב-Tiingo", max_tools=6)
    assert len(filtered_agent.tools) <= 6
    assert search_hybrid_specs in filtered_agent.tools
    assert bundle.finance.tiingo in filtered_agent.tools
    assert bundle.travel_health.flights not in filtered_agent.tools


def test_ops_run_resolve_runner_passes_prompt_to_fast_agent() -> None:
    bundle = MCPToolBundle()
    base_fast = build_fast_ops_agent(bundle)
    captured: list[str | None] = []

    def _spy_fast(b: MCPToolBundle, *, prompt: str | None = None):
        captured.append(prompt)
        return build_fast_ops_agent(b, prompt=prompt)

    fake_ops_main = SimpleNamespace(
        state={"fast_agent": base_fast, "mcp_bundle": bundle},
        settings=get_ops_settings(),
        build_fast_ops_agent=_spy_fast,
    )
    resolved = _resolve_runner(fake_ops_main, use_fast=True, prompt="בדוק מיילים חדשים")
    assert captured == ["בדוק מיילים חדשים"]
    assert len(resolved.tools) <= get_ops_settings().fast_ops_max_tools
