"""Phase 8 tests: Lifestyle (Commute, Vacation/Airbnb, Focus/Spotify) & SmartHome HITL separation."""

from __future__ import annotations

from services.ops_agent_service.agents_lifestyle import (
    FocusAndMoodEnvironmentAgent,
    LocalConciergeAndCommuteAgent,
    VacationAndStayPlannerAgent,
)
from services.ops_agent_service.agents_personal import SmartHomeRoutineAgent
from services.ops_agent_service.mcp_connectors_lifestyle import airbnb_search_mock


def test_local_concierge_and_commute_is_read_only():
    agent = LocalConciergeAndCommuteAgent()
    res = agent.check_commute("Tel Aviv", "Herzliya", buffer_minutes=15)
    assert res["read_only"] is True
    assert res["leave_before_minutes"] == 43
    assert "C" in res["weather"]


def test_vacation_and_stay_planner_budgets_airbnb_output_and_compares():
    huge_payload = "\n".join(f"Listing {i}: " + ("description " * 20) for i in range(80))
    budgeted = airbnb_search_mock("Athens", raw_payload=huge_payload)
    assert len(budgeted) <= 4000
    assert "[OUTPUT_BUDGET_APPLIED:" in budgeted

    agent = VacationAndStayPlannerAgent()
    options, hitl = agent.compare_stays("Athens", max_price=850.0, save_to="airtable")
    assert len(options) == 2
    assert all(o.nightly_price <= 850.0 for o in options)
    assert all(o.weather_outlook for o in options)
    assert hitl is not None and hitl["action_type"] == "airtable_record_create"


def test_focus_and_mood_environment_agent_deep_work_mode():
    agent = FocusAndMoodEnvironmentAgent()
    res = agent.activate_deep_work(room="office")
    assert res["scene"]["entity_id"] == "light.office"
    assert res["scene"]["is_sensitive"] is False
    action_types = {a["action_type"] for a in res["hitl_actions"]}
    assert action_types == {"spotify_playback_control", "ha_scene_safe"}


def test_smart_home_strict_separation_between_safe_and_sensitive_actions():
    agent = SmartHomeRoutineAgent()

    safe_prop, safe_hitl = agent.propose_action("light.office", "turn_on", "Meeting started")
    assert safe_prop.is_sensitive is False
    assert safe_hitl is not None and safe_hitl["action_type"] == "ha_scene_safe"

    lock_prop, lock_hitl = agent.propose_action("lock.front_door", "unlock", "Guest arrived")
    assert lock_prop.is_sensitive is True
    assert lock_hitl is not None and lock_hitl["action_type"] == "ha_sensitive_action"

    alarm_prop, alarm_hitl = agent.propose_action("alarm_control_panel.home", "disarm", "Arrived home")
    assert alarm_prop.is_sensitive is True
    assert alarm_hitl is not None and alarm_hitl["action_type"] == "ha_sensitive_action"
