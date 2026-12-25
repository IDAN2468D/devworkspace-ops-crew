"""Offline tests for Phase 35A: SubscriptionVampireAgent (#40), MCP #78, HITL & Telegram /subs."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from services.hitl_service.handlers import WRITE_HANDLERS, build_dry_run_preview
from services.hitl_service.policy_engine import HITLPolicyEngine
from services.mcp_server_service.tools_registry import TOOL_REGISTRY, check_tool_role_permission
from services.mcp_server_service.tools_subscriptions import subscription_vampire_audit
from services.notification_service.services.command_router import _dispatch_slash_command
from services.notification_service.services.subs_commands import handle_subs_command
from services.ops_agent_service.agents_subscriptions import build_subscription_vampire_agent
from services.ops_agent_service.domain_router import build_domain_members, classify_domains
from services.ops_agent_service.mcp_connectors import MCPToolBundle
from services.ops_agent_service.subscription_hunter import (
    get_burn_summary,
    list_subscriptions,
    scan_subscriptions,
)
from shared.events_topics import ALL_TOPICS, TOPIC_SUBS_VAMPIRE_DETECTED
from shared.rbac import check_mcp_tool_permission


def test_scan_detects_hike_duplicate_dormant_and_masks_pan(tmp_path: Path) -> None:
    db = tmp_path / "subs.db"
    old_date = (datetime.now(UTC) - timedelta(days=90)).strftime("%Y-%m-%d")
    today = datetime.now(UTC).strftime("%Y-%m-%d")
    stmt = (
        f"Netflix 54.90 {old_date}\n"
        f"Netflix 69.90 4532-1234-5678-9012 {today}\n"
        f"CloudBox 30.00 {today}\n"
        f"CloudBox 30.00 {today}\n"
        f"OldGym 120.00 {old_date}"
    )
    report = scan_subscriptions(stmt, tenant_id="acme", db_path=db)
    assert report.read_only is True
    assert report.untrusted_source == "subs_statement"
    assert report.masked_pan_count >= 1
    assert len(report.price_hikes) == 1
    netflix = report.price_hikes[0]
    assert netflix.vendor == "Netflix"
    assert netflix.price_hike_pct > 10.0
    assert netflix.price_hike_alert is True
    assert netflix.card_last4_masked.endswith("9012")
    assert "4532-1234-5678" not in netflix.card_last4_masked
    assert "CloudBox" in report.duplicates
    by_vendor = {r.vendor: r for r in report.subscriptions}
    assert "unused_candidate" in by_vendor["OldGym"].flags
    assert report.monthly_burn_ils == pytest.approx(219.9, abs=0.01)
    assert report.annual_burn_ils == pytest.approx(219.9 * 12, abs=0.05)


def test_tenant_isolation_and_burn_summary(tmp_path: Path) -> None:
    db = tmp_path / "subs_iso.db"
    scan_subscriptions("Spotify 25.00\nFigma 55.00", tenant_id="t_alpha", db_path=db)
    scan_subscriptions("Adobe 99.00", tenant_id="t_beta", db_path=db)

    alpha = list_subscriptions(tenant_id="t_alpha", db_path=db)
    beta = list_subscriptions(tenant_id="t_beta", db_path=db)
    assert {r.vendor for r in alpha} == {"Spotify", "Figma"}
    assert {r.vendor for r in beta} == {"Adobe"}

    burn = get_burn_summary(tenant_id="t_alpha", db_path=db)
    assert burn.count == 2 and burn.monthly_burn_ils == pytest.approx(80.0, abs=0.01)
    assert burn.annual_burn_ils == pytest.approx(960.0, abs=0.01)


def test_mcp_tool_78_actions_and_rbac(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SUBS_DB_PATH", str(tmp_path / "mcp_subs.db"))
    assert len(TOOL_REGISTRY) == 82
    assert "subscription_vampire_audit" in TOOL_REGISTRY
    assert TOPIC_SUBS_VAMPIRE_DETECTED in ALL_TOPICS
    assert check_mcp_tool_permission("viewer", "subscription_vampire_audit") is False
    assert check_mcp_tool_permission("developer", "subscription_vampire_audit") is True
    assert check_tool_role_permission("operator", "subscription_vampire_audit", {"action": "propose_cancel_draft"}) is False
    assert check_tool_role_permission("developer", "subscription_vampire_audit", {"action": "propose_cancel_draft"}) is True

    res = subscription_vampire_audit(
        action="scan",
        statement_text="Netflix 50.00 | Netflix 65.00 4532-1234-5678-9012",
        tenant_id="t1",
    )
    assert res["ok"] is True and res["untrusted_source"] == "subs_statement"
    assert len(res["price_hikes"]) == 1
    assert "4532-1234-5678" not in str(res)

    lst = subscription_vampire_audit(action="list", tenant_id="t1")
    other = subscription_vampire_audit(action="list", tenant_id="t2")
    assert lst["ok"] is True and lst["count"] == 1
    assert other["ok"] is True and other["count"] == 0

    burn = subscription_vampire_audit(action="burn_summary", tenant_id="t1")
    assert burn["ok"] is True and burn["monthly_burn_ils"] == pytest.approx(65.0, abs=0.01)

    draft = subscription_vampire_audit(
        action="propose_cancel_draft",
        vendor="Netflix",
        monthly_ils=65.0,
        reason="Price hike",
        tenant_id="t1",
    )
    assert draft["ok"] is True and draft["hitl_required"] is True
    assert draft["executed"] is False and draft["allow_auto_approve"] is False
    assert draft["approval_action"] == "subscription_cancel_draft"
    assert draft["risk_level"] == "HIGH"

    bad = subscription_vampire_audit(action="auto_cancel_now")
    assert bad["ok"] is False and bad["status_code"] == 400 and bad["error_code"] == "INVALID_ACTION"
    empty = subscription_vampire_audit(action="scan", statement_text="   ")
    assert empty["ok"] is False and empty["status_code"] == 400


def test_subs_hitl_policy_and_handler() -> None:
    policy = HITLPolicyEngine().get_rule("subscription_cancel_draft")
    assert policy.risk_level.value == "HIGH"
    assert policy.allow_auto_approve is False
    assert policy.ttl_seconds == 900

    assert "subscription_cancel_draft" in WRITE_HANDLERS
    preview = build_dry_run_preview("subscription_cancel_draft", {"vendor": "Netflix", "monthly_ils": 65.0})
    assert preview["tenant_id"] == "default"
    res = WRITE_HANDLERS["subscription_cancel_draft"]({"vendor": "Netflix", "monthly_ils": 65.0})
    assert res["status"] == "executed" and res["tenant_id"] == "default"


def test_subs_domain_routing_and_agent_builder() -> None:
    assert "finance" in classify_domains("סרוק מנויים כפולים והתייקרות netflix")
    from agno.models.google import Gemini

    def _mk() -> Gemini:
        return Gemini(id="gemini-3.5-flash-lite", api_key=None)

    agent = build_subscription_vampire_agent(_mk())
    assert agent.name == "SubscriptionVampireAgent"
    members = build_domain_members(["finance"], MCPToolBundle(), _mk)
    assert any(m.name == "SubscriptionVampireAgent" for m in members)


@pytest.mark.asyncio
async def test_telegram_subs_commands(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SUBS_DB_PATH", str(tmp_path / "tg_subs.db"))
    sent: list[str] = []

    async def _fake_send(_chat_id: str, text: str, **_kw: object) -> None:
        sent.append(text)

    r_scan = await _dispatch_slash_command(
        "chat-1", "/subs scan Netflix 54.90 | Netflix 69.90 4532-1234-5678-9012", _fake_send,
    )
    assert r_scan["ok"] is True
    assert "4532-1234-5678" not in sent[-1]

    r_burn = await _dispatch_slash_command("chat-1", "/subs burn", _fake_send)
    assert r_burn["ok"] is True and r_burn["type"] == "subs_burn"

    r_cancel = await handle_subs_command(
        "chat-1", "cancel Netflix", user_role="developer", send_fn=_fake_send,
    )
    assert r_cancel["ok"] is True and r_cancel["hitl_required"] is True
    assert r_cancel["executed"] is False and r_cancel["allow_auto_approve"] is False
