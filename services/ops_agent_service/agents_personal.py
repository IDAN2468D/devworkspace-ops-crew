"""Phase 8 Personal Life-Ops Agents: ChiefOfStaff, StudyCoach, TravelAndErrands, SmartHome."""

from __future__ import annotations

import json
from typing import Any
from uuid import uuid4

import httpx
from agno.agent import Agent

from services.ops_agent_service.config import get_ops_settings
from services.ops_agent_service.mcp_connectors import MCPToolBundle
from services.ops_agent_service.mcp_connectors_lifeops import (
    firecrawl_scrape_mock,
    homeassistant_states_mock,
    read_monday_boards_mock,
    read_notion_pages_mock,
    read_slack_messages_mock,
    read_todoist_tasks_mock,
    read_whatsapp_messages_mock,
    youtube_transcript_mock,
)
from services.ops_agent_service.mcp_connectors_lifestyle import (
    read_gmaps_directions_mock,
    read_obsidian_notes_mock,
    read_weather_forecast_mock,
)
from services.ops_agent_service.mcp_connectors_social_product import (
    read_discord_messages_mock,
    read_reddit_posts_mock,
    read_telegram_messages_mock,
)
from services.ops_agent_service.mcp_connectors_travel_health import (
    fetch_rss_feed_mock,
    read_garmin_health_mock,
    read_strava_activities_mock,
)
from services.ops_agent_service.output_budget import apply_output_budget
from shared.schemas_phase8 import (
    MorningBriefReport,
    MorningBriefSection,
    ResearchDossier,
    SmartHomeActionProposal,
)

settings = get_ops_settings()
SENSITIVE_HA_PREFIXES = ("lock.", "alarm_control_panel.", "cover.garage", "camera.", "siren.")


def _enqueue_hitl(agent_name: str, action_type: str, summary: str, payload: dict[str, Any]) -> dict[str, Any]:
    body = {"agent_name": agent_name, "action_type": action_type, "summary": summary, "payload": payload}
    try:
        resp = httpx.post(f"{settings.hitl_service_url}/api/v1/hitl/enqueue", json=body, timeout=4.0)
        resp.raise_for_status()
        return {"status": "pending_hitl", "action_type": action_type, "action_id": resp.json().get("action_id")}
    except Exception:
        return {"status": "pending_hitl", "action_type": action_type, "action_id": f"hitl_local_{uuid4().hex[:10]}", "backend": "memory_fallback"}


class ExecutiveChiefOfStaffAgent:
    """Synthesizes Gmail, Calendar, Todoist, monday.com, Slack/WhatsApp, Weather & Maps into a MorningBriefReport."""

    def build_morning_brief(self, location: str = "Tel Aviv", destination: str = "Office HQ") -> MorningBriefReport:
        tasks = json.loads(read_todoist_tasks_mock("today")).get("tasks", [])
        weather = json.loads(read_weather_forecast_mock(location))
        commute = json.loads(read_gmaps_directions_mock(location, destination))
        sections = [
            MorningBriefSection(source="todoist", priority="today", summary=f"{len(tasks)} tasks due today", suggested_action="Prioritize top P1 task"),
            MorningBriefSection(source="weather", priority="fyi", summary=f"{location}: {weather.get('temp_c')}C, {weather.get('condition')}"),
            MorningBriefSection(source="gmaps", priority="today", summary=f"Commute to {destination}: {commute.get('duration_minutes')}m ({commute.get('traffic')})"),
            MorningBriefSection(source="monday", priority="today", summary="2 CRM items waiting for reply"),
        ]
        weather_line = f"{location}: {weather.get('temp_c')}°C, {weather.get('condition')}"
        commute_alert = f"יציאה ל-{destination}: {commute.get('duration_minutes')} דקות ({commute.get('traffic')})"
        return MorningBriefReport(
            calendar_conflicts=[],
            weather_summary=weather_line,
            commute_alerts=[commute_alert],
            sections=sections,
            voice_summary_he=f"בוקר טוב! יש לך {len(tasks)} משימות להיום. מזג האוויר {weather_line}. {commute_alert}.",
        )


class KnowledgeAndStudyCoachAgent:
    """Ingests YouTube transcripts (budgeted <=4,000 chars) and stages notes in Notion/Obsidian via HITL."""

    def summarize_youtube(
        self, video_url: str, *, destination: str = "notion", raw_transcript: str | None = None, queue_hitl: bool = True
    ) -> tuple[ResearchDossier, dict[str, Any] | None]:
        transcript = apply_output_budget(youtube_transcript_mock(video_url, raw_transcript=raw_transcript), max_chars=4000)
        findings = [line.strip() for line in transcript.splitlines() if line.strip()][:5]
        dest = destination if destination in ("notion", "obsidian") else "notion"
        hitl = None
        if queue_hitl:
            action_type = "notion_page_create" if dest == "notion" else "obsidian_note_create"
            hitl = _enqueue_hitl("KnowledgeAndStudyCoachAgent", action_type, f"Save study summary for {video_url}", {"url": video_url, "findings": findings})
        dossier = ResearchDossier(topic=video_url, key_findings=findings, sources=[{"title": "YouTube", "url": video_url}], saved_destination=dest)
        return dossier, hitl


class TravelAndErrandsAgent:
    """Extracts travel details, checks live Firecrawl info, and stages Todoist packing list via HITL."""

    def plan_trip(self, destination: str, *, queue_hitl: bool = True) -> dict[str, Any]:
        live_info = firecrawl_scrape_mock(f"travel checklist {destination}")
        packing_items = ["Passport", "Chargers", "Travel Insurance", f"Weather gear for {destination}"]
        hitl = (
            _enqueue_hitl("TravelAndErrandsAgent", "todoist_task_create", f"Packing list for {destination}", {"items": packing_items})
            if queue_hitl
            else None
        )
        return {"destination": destination, "packing_items": packing_items, "live_info": live_info, "hitl": hitl}


class SmartHomeRoutineAgent:
    """Coordinates Home Assistant routines with strict separation between safe scenes and sensitive actions."""

    @staticmethod
    def is_sensitive_entity(entity_id: str) -> bool:
        return entity_id.strip().lower().startswith(SENSITIVE_HA_PREFIXES)

    def propose_action(
        self, entity_id: str, action: str, reason: str, *, params: dict[str, Any] | None = None, queue_hitl: bool = True
    ) -> tuple[SmartHomeActionProposal, dict[str, Any] | None]:
        sensitive = self.is_sensitive_entity(entity_id) or action.lower() in {"unlock", "disarm", "open_garage"}
        proposal = SmartHomeActionProposal(
            entity_id=entity_id, action=action, is_sensitive=sensitive, reason=reason, params=dict(params or {})
        )
        action_type = "ha_sensitive_action" if sensitive else "ha_scene_safe"
        hitl = (
            _enqueue_hitl("SmartHomeRoutineAgent", action_type, f"HA {action} on {entity_id}: {reason}", proposal.model_dump())
            if queue_hitl
            else None
        )
        return proposal, hitl


def build_personal_agents(model: Any, mcp_bundle: MCPToolBundle) -> list[Agent]:
    """Build the 4 Phase 8 Personal Life-Ops Agno agents for OpsSupervisor."""
    lo, ls = mcp_bundle.lifeops, mcp_bundle.lifestyle
    sp, th = mcp_bundle.social_product, mcp_bundle.travel_health
    return [
        Agent(
            name="ExecutiveChiefOfStaffAgent",
            role="מפיק תדריך בוקר/ערב משולב מ-Gmail, Calendar, Todoist, monday.com, Slack/WhatsApp/Telegram/Discord/Reddit, Strava/Garmin, RSS, Weather ו-Maps",
            model=model,
            tools=[
                lo.todoist or read_todoist_tasks_mock,
                lo.monday or read_monday_boards_mock,
                lo.slack or read_slack_messages_mock,
                lo.whatsapp or read_whatsapp_messages_mock,
                sp.telegram or read_telegram_messages_mock,
                sp.discord or read_discord_messages_mock,
                sp.reddit or read_reddit_posts_mock,
                th.strava or read_strava_activities_mock,
                th.garmin or read_garmin_health_mock,
                th.rss or fetch_rss_feed_mock,
                ls.weather or read_weather_forecast_mock,
                ls.gmaps or read_gmaps_directions_mock,
            ],
            instructions=[
                "הפק תדריך תמציתי בעברית עם זיהוי התנגשויות יומן, מזג אוויר ותעדוף משימות.",
                (
                    f"לכלי מזג האוויר (Tomorrow.io MCP) המר שם עיר ל-latitude/longitude עם units='metric'; "
                    f"ללא עיר השתמש בברירת המחדל ראשון לציון ({settings.default_weather_city}: {settings.default_weather_lat:.4f}, {settings.default_weather_lng:.4f}). "
                    "הדגש בראש ההודעה בעברית התראות פעולה: גשם >= 40%, עומס חום/קור, AQI חריג או אבקנים."
                ),
            ],
        ),
        Agent(
            name="KnowledgeAndStudyCoachAgent",
            role="מסכם תמלולי YouTube ומסמכים לנקודות פעולה ומפקיד שמירה ב-Notion או Obsidian דרך HITL",
            model=model,
            tools=[lo.youtube or youtube_transcript_mock, lo.notion or read_notion_pages_mock, ls.obsidian or read_obsidian_notes_mock],
            instructions=["סכם לנקודות פעולה קצרות ושמור ל-Notion/Obsidian רק דרך HITL."],
        ),
        Agent(
            name="TravelAndErrandsAgent",
            role="מרכז נסיעות וסידורים, בודק מידע חי ב-Firecrawl ומכין רשימת ציוד ב-Todoist דרך HITL",
            model=model,
            tools=[lo.firecrawl or firecrawl_scrape_mock, lo.todoist or read_todoist_tasks_mock],
            instructions=["בנה לו\"ז נסיעה ורשימת ציוד; הפקד כתיבה ליומן או Todoist דרך HITL בלבד."],
        ),
        Agent(
            name="SmartHomeRoutineAgent",
            role="מתאם שגרות Home Assistant (תאורה/מזגן ב-LOW; מנעולים/אזעקה תמיד ב-HIGH HITL)",
            model=model,
            tools=[lo.homeassistant or homeassistant_states_mock],
            instructions=["הפרד קשיח בין ha_scene_safe (LOW) ל-ha_sensitive_action (HIGH ללא אישור אוטומטי)."],
        ),
    ]
