"""Offline tests for Phase 34B: CareerInterviewCoachAgent (#39), MCP #77, HITL & Telegram /career."""

from __future__ import annotations

from pathlib import Path

import pytest

from services.hitl_service.handlers import WRITE_HANDLERS, build_dry_run_preview
from services.hitl_service.policy_engine import HITLPolicyEngine
from services.mcp_server_service.tools_career import career_interview_coach
from services.mcp_server_service.tools_registry import TOOL_REGISTRY, check_tool_role_permission
from services.notification_service.services.career_commands import handle_career_command
from services.notification_service.services.command_router import _dispatch_slash_command
from services.ops_agent_service.agents_career import build_career_coach_agent
from services.ops_agent_service.career_coach import (
    generate_interview_drill,
    list_applications,
    match_job_description,
    track_application,
)
from services.ops_agent_service.domain_router import build_domain_members, classify_domains
from services.ops_agent_service.mcp_connectors import MCPToolBundle
from shared.events_topics import ALL_TOPICS, TOPIC_CAREER_DRILL_COMPLETED
from shared.rbac import check_mcp_tool_permission


def test_job_match_deterministic_score_and_no_fabrication() -> None:
    report = match_job_description(
        "Looking for Python, FastAPI, Kubernetes, Kafka, Rust",
        ["Python", "FastAPI", "Kubernetes", "Kafka"],
        role_title="Senior Backend Engineer",
        company="Acme",
    )
    assert report.read_only is True
    assert report.fit_score == 80
    assert set(report.matched_skills) == {"python", "fastapi", "kubernetes", "kafka"}
    assert report.missing_skills == ["rust"]
    assert '<untrusted_data source="job_posting">' in report.isolated_posting
    assert all("rust" not in b.lower() for b in report.tailored_cv_bullets)


def test_interview_drills_and_tenant_isolated_pipeline(tmp_path: Path) -> None:
    drill = generate_interview_drill(topic="ai_agents", difficulty="senior")
    assert drill.read_only is True
    assert drill.topic == "ai_agents"
    assert len(drill.rubric_points) >= 3
    assert len(drill.sample_outline) >= 1

    db_file = tmp_path / "career_test.db"
    rec = track_application(
        company="Wix", role="Senior AI Engineer", status="applied",
        tenant_id="default", db_path=db_file,
    )
    assert rec.app_id.startswith("app-")
    default_rows = list_applications(tenant_id="default", db_path=db_file)
    other_rows = list_applications(tenant_id="other", db_path=db_file)
    assert len(default_rows) == 1 and default_rows[0].company == "Wix"
    assert other_rows == []


def test_mcp_tool_77_actions_and_rbac(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CAREER_DB_PATH", str(tmp_path / "mcp_career.db"))
    assert len(TOOL_REGISTRY) == 84
    assert "career_interview_coach" in TOOL_REGISTRY
    assert TOPIC_CAREER_DRILL_COMPLETED in ALL_TOPICS
    assert check_mcp_tool_permission("viewer", "career_interview_coach") is True
    assert check_tool_role_permission("viewer", "career_interview_coach", {"action": "match_job"}) is True
    assert check_tool_role_permission("viewer", "career_interview_coach", {"action": "interview_drill"}) is True
    assert check_tool_role_permission("viewer", "career_interview_coach", {"action": "list_applications"}) is True
    assert check_tool_role_permission("viewer", "career_interview_coach", {"action": "track_application"}) is False
    assert check_tool_role_permission("viewer", "career_interview_coach", {"action": "propose_outreach_draft"}) is False
    assert check_tool_role_permission("developer", "career_interview_coach", {"action": "propose_outreach_draft"}) is True

    m = career_interview_coach(action="match_job", job_description="Python, FastAPI, Rust", user_skills=["Python", "FastAPI"])
    assert m["ok"] is True and m["fit_score"] == 67

    d = career_interview_coach(action="interview_drill", topic="kubernetes")
    assert d["ok"] is True and d["topic"] == "kubernetes"

    tr = career_interview_coach(action="track_application", company="Wiz", role="AI Engineer", status="applied", tenant_id="t1")
    assert tr["ok"] is True
    assert len(career_interview_coach(action="list_applications", tenant_id="t1")["applications"]) == 1
    assert len(career_interview_coach(action="list_applications", tenant_id="t2")["applications"]) == 0

    out = career_interview_coach(action="propose_outreach_draft", company="Wiz", role="AI Engineer", tenant_id="default")
    assert out["ok"] is True
    assert out["hitl_required"] is True
    assert out["executed"] is False
    assert out["allow_auto_approve"] is False
    assert out["approval_action"] == "career_outreach_draft"

    bad = career_interview_coach(action="auto_apply_all")
    assert bad["ok"] is False and bad["status_code"] == 400 and bad["error_code"] == "INVALID_ACTION"


def test_career_hitl_policy_and_handler() -> None:
    policy = HITLPolicyEngine().get_rule("career_outreach_draft")
    assert policy.risk_level.value == "MEDIUM"
    assert policy.allow_auto_approve is False
    assert policy.ttl_seconds == 900

    assert "career_outreach_draft" in WRITE_HANDLERS
    preview = build_dry_run_preview("career_outreach_draft", {"company": "Wiz", "role": "AI Engineer"})
    assert preview["tenant_id"] == "default" and preview["auto_send"] is False
    res = WRITE_HANDLERS["career_outreach_draft"]({"company": "Wiz", "role": "AI Engineer"})
    assert res["status"] == "executed" and res["sent"] is False and res["tenant_id"] == "default"


def test_career_domain_routing_and_agent_builder() -> None:
    assert "personal" in classify_domains("הכנה לראיון טכני system design וקורות חיים")
    from agno.models.google import Gemini

    def _mk() -> Gemini:
        return Gemini(id="gemini-3.5-flash-lite", api_key=None)

    agent = build_career_coach_agent(_mk())
    assert agent.name == "CareerInterviewCoachAgent"
    members = build_domain_members(["personal"], MCPToolBundle(), _mk)
    assert any(m.name == "CareerInterviewCoachAgent" for m in members)


@pytest.mark.asyncio
async def test_telegram_career_commands_and_router(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CAREER_DB_PATH", str(tmp_path / "tg_career.db"))
    sent: list[str] = []

    async def _fake_send(_chat_id: str, text: str, **_kw: object) -> None:
        sent.append(text)

    r_match = await handle_career_command("chat-1", "match Python FastAPI Kubernetes Kafka Rust", send_fn=_fake_send)
    assert r_match["ok"] is True and r_match["report"]["fit_score"] == 80

    r_int = await _dispatch_slash_command("chat-1", "/career interview system_design", _fake_send)
    assert r_int["ok"] is True and r_int["drill"]["topic"] == "system_design"

    r_forb = await handle_career_command("chat-1", "track Wix | Senior AI Engineer | applied", user_role="viewer", send_fn=_fake_send)
    assert r_forb["ok"] is False and r_forb["status_code"] == 403

    r_tr = await handle_career_command("chat-1", "track Wix | Senior AI Engineer | applied", user_role="admin", tenant_id="default", send_fn=_fake_send)
    assert r_tr["ok"] is True and r_tr["application"]["status"] == "applied"

    r_list = await handle_career_command("chat-1", "list", tenant_id="default", send_fn=_fake_send)
    assert r_list["ok"] is True and len(r_list["applications"]) == 1
