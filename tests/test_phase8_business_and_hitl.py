"""Phase 8 tests: HITL v2 16-action policies & handlers, Scheduler Life-Ops jobs, and MCP Gateway tools + RBAC."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from services.hitl_service import db as hitl_db
from services.hitl_service import main as hitl_main
from services.hitl_service.handlers import PHASE8_HANDLERS, WRITE_HANDLERS, build_dry_run_preview
from services.hitl_service.handlers_phase8 import EXECUTED_PHASE8_ACTIONS
from services.hitl_service.policy_engine import HITLPolicyEngine, RiskLevel
from services.mcp_server_service import tools_lifeops
from services.mcp_server_service.tools_registry import (
    TOOL_REGISTRY,
    check_tool_role_permission,
    get_tool_entry,
    list_tool_definitions,
)
from services.scheduler_service import db as scheduler_db
from services.scheduler_service import main as scheduler_main
from services.scheduler_service.lifeops_jobs import (
    COMMUTE_MEETING_CHECK_JOB_ID,
    CRM_FOLLOWUP_SCAN_JOB_ID,
    LIFEOPS_JOB_TYPES,
    LIFEOPS_MORNING_BRIEF_JOB_ID,
    TOPIC_COMMUTE_ALERT_READY,
    TOPIC_CRM_FOLLOWUP_DUE,
    TOPIC_FINANCE_RECEIPT_FLAGGED,
    TOPIC_LIFEOPS_BRIEF_READY,
    WEEKLY_RECEIPT_AUDIT_JOB_ID,
    build_lifeops_jobs,
    dispatch_lifeops_job,
    register_lifeops_jobs,
)
from shared.events import KafkaEventBus

EXPECTED_PHASE8_POLICIES: dict[str, tuple[RiskLevel, int, bool]] = {
    "notion_page_create": (RiskLevel.LOW, 3600, True),
    "obsidian_note_create": (RiskLevel.LOW, 3600, True),
    "todoist_task_create": (RiskLevel.LOW, 3600, True),
    "airtable_record_create": (RiskLevel.LOW, 3600, True),
    "canva_export_design": (RiskLevel.LOW, 1800, True),
    "canva_create_design": (RiskLevel.HIGH, 1800, False),
    "spotify_playback_control": (RiskLevel.LOW, 600, True),
    "ha_scene_safe": (RiskLevel.LOW, 900, True),
    "monday_item_update": (RiskLevel.MEDIUM, 3600, True),
    "hubspot_task_create": (RiskLevel.MEDIUM, 3600, True),
    "canva_design_edit": (RiskLevel.MEDIUM, 1800, True),
    "slack_post_message": (RiskLevel.MEDIUM, 1800, False),
    "whatsapp_send_message": (RiskLevel.HIGH, 1800, False),
    "ha_sensitive_action": (RiskLevel.HIGH, 900, False),
    "zapier_trigger_action": (RiskLevel.HIGH, 1800, False),
    "stripe_create_refund": (RiskLevel.CRITICAL, 900, False),
    "stripe_cancel_subscription": (RiskLevel.CRITICAL, 900, False),
}

SAMPLE_PAYLOADS: dict[str, dict[str, Any]] = {
    "notion_page_create": {"title": "Study Summary", "parent_id": "page_123"},
    "obsidian_note_create": {"path": "Notes/ai-summary.md", "content": "# Summary"},
    "todoist_task_create": {"content": "Pack passport", "project_id": "travel", "due_string": "tomorrow"},
    "airtable_record_create": {"table": "VacationStays", "fields": {"name": "Tel Aviv Loft"}},
    "canva_export_design": {"design_id": "dsn_01", "format": "pdf"},
    "canva_create_design": {"brief": "Modern Hebrew tech event flyer", "format": "Flyer (Portrait A4)"},
    "spotify_playback_control": {"command": "play", "playlist_uri": "spotify:playlist:deep_work"},
    "ha_scene_safe": {"entity_id": "scene.deep_work_lights", "action": "turn_on"},
    "monday_item_update": {"item_id": "item_99", "status": "Follow-Up Sent", "previous_status": "Waiting"},
    "hubspot_task_create": {"deal_id": "deal_401", "subject": "Send revised quote"},
    "canva_design_edit": {"design_id": "dsn_01", "changes": {"headline": "Q1 Launch"}},
    "slack_post_message": {"channel": "#ops-updates", "text": "Morning brief posted"},
    "whatsapp_send_message": {"to": "+972501234567", "text": "Follow-up message"},
    "ha_sensitive_action": {"entity_id": "lock.front_door", "action": "unlock"},
    "zapier_trigger_action": {"zap_name": "sync_invoice_to_erp", "params": {"invoice_id": "inv_7"}},
    "stripe_create_refund": {"charge_id": "ch_dup_101", "amount": 249.0, "currency": "ILS", "rollback_acknowledged": True},
    "stripe_cancel_subscription": {"subscription_id": "sub_901", "reason": "duplicate", "rollback_acknowledged": True},
}


def test_phase8_hitl_policies_all_16_rules_and_high_critical_blocks() -> None:
    engine = HITLPolicyEngine()
    assert len(EXPECTED_PHASE8_POLICIES) == 17

    for action_type, (expected_risk, expected_ttl, expected_auto) in EXPECTED_PHASE8_POLICIES.items():
        rule = engine.get_rule(action_type)
        assert rule.risk_level is expected_risk, f"{action_type} risk mismatch"
        assert rule.ttl_seconds == expected_ttl, f"{action_type} ttl mismatch"
        assert rule.allow_auto_approve is expected_auto, f"{action_type} allow_auto_approve mismatch"

        evaluation = engine.evaluate(action_type, auto_approve=True)
        if expected_risk in {RiskLevel.HIGH, RiskLevel.CRITICAL}:
            assert rule.allow_auto_approve is False
            assert evaluation.auto_approve_allowed is False
            assert evaluation.block_reason is not None
        elif not expected_auto:
            assert evaluation.auto_approve_allowed is False
            assert evaluation.block_reason is not None
        else:
            assert evaluation.auto_approve_allowed is True
            assert evaluation.block_reason is None


def test_phase8_dry_run_previews_and_handler_executions() -> None:
    EXECUTED_PHASE8_ACTIONS.clear()
    assert len(PHASE8_HANDLERS) == 17

    for action_type, payload in SAMPLE_PAYLOADS.items():
        assert action_type in WRITE_HANDLERS
        preview = build_dry_run_preview(action_type, payload)
        assert preview["kind"] == "phase8_lifeops"
        assert preview["action_type"] == action_type
        assert preview["target"]
        assert action_type in preview["summary_line"]

        result = WRITE_HANDLERS[action_type](payload)
        assert result["mode"] == "dry_run"
        assert result["action_type"] == action_type
        assert result["execution_ref"].startswith("p8_")
        assert "rollback_payload" in result

    assert len(EXECUTED_PHASE8_ACTIONS) == 17


def test_hitl_api_blocks_auto_approve_for_phase8_high_and_critical(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    engine = create_engine(f"sqlite:///{(tmp_path / 'hitl_p8.db').as_posix()}", future=True, connect_args={"check_same_thread": False})
    session_local = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    hitl_db.init_hitl_db(engine)
    monkeypatch.setattr(hitl_db, "engine", engine)
    monkeypatch.setattr(hitl_db, "SessionLocal", session_local)
    monkeypatch.setattr(hitl_main, "get_hitl_session", lambda: session_local())
    try:
        with TestClient(hitl_main.app) as client:
            for action_type in ("whatsapp_send_message", "ha_sensitive_action", "zapier_trigger_action", "stripe_create_refund", "stripe_cancel_subscription"):
                resp = client.post(
                    "/api/v1/hitl/enqueue",
                    json={
                        "agent_name": "Phase8TestAgent",
                        "action_type": action_type,
                        "summary": f"Attempt auto-approve on {action_type}",
                        "payload": SAMPLE_PAYLOADS[action_type],
                        "auto_approve": True,
                    },
                )
                assert resp.status_code == 403, f"Expected 403 for {action_type}, got {resp.status_code}"

            # LOW-risk action succeeds with auto_approve=True
            ok_resp = client.post(
                "/api/v1/hitl/enqueue",
                json={
                    "agent_name": "SmartHomeRoutineAgent",
                    "action_type": "ha_scene_safe",
                    "summary": "Activate focus lighting",
                    "payload": SAMPLE_PAYLOADS["ha_scene_safe"],
                    "auto_approve": True,
                },
            )
            assert ok_resp.status_code == 200
            body = ok_resp.json()
            assert body["status"] == "executed"
            assert body["risk_level"] == "LOW"
    finally:
        engine.dispose()


@pytest.mark.asyncio
async def test_scheduler_lifeops_jobs_dispatch_and_kafka_topics() -> None:
    jobs = build_lifeops_jobs()
    assert set(jobs.keys()) == {
        LIFEOPS_MORNING_BRIEF_JOB_ID,
        WEEKLY_RECEIPT_AUDIT_JOB_ID,
        CRM_FOLLOWUP_SCAN_JOB_ID,
        COMMUTE_MEETING_CHECK_JOB_ID,
    }
    assert jobs[LIFEOPS_MORNING_BRIEF_JOB_ID].cron_expression == "0 8 * * *"
    assert jobs[WEEKLY_RECEIPT_AUDIT_JOB_ID].cron_expression == "0 9 * * 0"
    assert jobs[CRM_FOLLOWUP_SCAN_JOB_ID].cron_expression == "0 10 * * 1,4"
    assert jobs[COMMUTE_MEETING_CHECK_JOB_ID].cron_expression == "*/15 * * * *"

    local_store: dict[str, Any] = {}
    assert len(register_lifeops_jobs(local_store)) == 4
    assert register_lifeops_jobs(local_store) == []

    bus = KafkaEventBus(service_name="scheduler-service", enabled=False)
    for job_type in LIFEOPS_JOB_TYPES:
        out = await dispatch_lifeops_job(job_type, event_bus=bus)
        assert out["job"] == job_type

    published_topics = [topic for topic, _ in bus.published_events]
    assert published_topics == [
        TOPIC_LIFEOPS_BRIEF_READY,
        TOPIC_FINANCE_RECEIPT_FLAGGED,
        TOPIC_CRM_FOLLOWUP_DUE,
        TOPIC_COMMUTE_ALERT_READY,
    ]
    with pytest.raises(ValueError, match="Unsupported lifeops job_type"):
        await dispatch_lifeops_job("unknown_lifeops_job", event_bus=bus)


def test_scheduler_startup_registers_lifeops_jobs_when_enabled(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    scheduler_db.configure_database(f"sqlite:///{(tmp_path / 'sched_p8.db').as_posix()}")
    monkeypatch.setattr(scheduler_main.settings, "scheduler_auto_start", True)
    with TestClient(scheduler_main.app) as client:
        resp = client.get("/api/v1/scheduler/jobs")
        assert resp.status_code == 200
        job_ids = {j["job_id"] for j in resp.json()}
        assert {
            LIFEOPS_MORNING_BRIEF_JOB_ID,
            WEEKLY_RECEIPT_AUDIT_JOB_ID,
            CRM_FOLLOWUP_SCAN_JOB_ID,
            COMMUTE_MEETING_CHECK_JOB_ID,
        }.issubset(job_ids)


@pytest.mark.asyncio
async def test_mcp_lifeops_gateway_tools_and_rbac() -> None:
    tools_lifeops.reset_mock_lifeops_store()
    phase8_tools = ("morning_brief_digest", "receipt_audit_summary", "lead_followup_scan", "commute_weather_check")
    names = {item["name"] for item in list_tool_definitions()}
    for tool_name in phase8_tools:
        assert tool_name in TOOL_REGISTRY
        assert tool_name in names
        assert get_tool_entry(tool_name) is not None

    # RBAC matrix
    assert check_tool_role_permission("viewer", "morning_brief_digest") is True
    assert check_tool_role_permission("viewer", "commute_weather_check") is True
    assert check_tool_role_permission("viewer", "receipt_audit_summary") is False
    assert check_tool_role_permission("viewer", "lead_followup_scan") is False
    for role in ("developer", "admin"):
        for tool_name in phase8_tools:
            assert check_tool_role_permission(role, tool_name) is True

    # Tool execution with In-Memory fallback
    brief = await tools_lifeops.morning_brief_digest(include_weather=True, include_commute=True, voice_reply=True)
    assert brief["status"] == "success"
    assert brief["weather_summary"]
    assert brief["commute_alerts"]
    assert brief["voice_summary_he"]

    receipts = await tools_lifeops.receipt_audit_summary(days=7, only_flagged=True)
    assert receipts["flagged_count"] == 1
    assert receipts["receipts"][0]["recommended_hitl_action"] == "stripe_create_refund"

    leads = await tools_lifeops.lead_followup_scan(min_silent_hours=72, source_system="hubspot")
    assert leads["due_count"] == 1
    assert leads["leads"][0]["lead_name"] == "Acme Retail"

    commute = await tools_lifeops.commute_weather_check(destination="Azrieli Tower, Tel Aviv", lead_minutes=60)
    assert commute["eta_minutes"] == 28
    assert commute["recommended_departure_in_minutes"] == 32

    with pytest.raises(ValueError, match="destination"):
        await tools_lifeops.commute_weather_check(destination="   ")
