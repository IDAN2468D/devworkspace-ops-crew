"""Phase 11C Travel, Health & Content Read-Only MCP connectors (4 servers) with offline fallback."""

from __future__ import annotations

import json
import logging
import os
from contextlib import AsyncExitStack
from dataclasses import dataclass
from typing import Any

from services.ops_agent_service.config import OpsAgentSettings
from services.ops_agent_service.guardrails import wrap_untrusted_data
from services.ops_agent_service.output_budget import budget_tool_output

logger = logging.getLogger(__name__)

# Strict Read-Only allowlists (agents CANNOT book flights or mutate health/feed data via MCP)
FLIGHTS_READ_TOOLS = ["search_flights", "get_cheapest_dates", "search_airports"]
STRAVA_READ_TOOLS = ["get_recent_activities", "get_activity_details", "get_athlete_stats"]
GARMIN_READ_TOOLS = ["get_sleep_summary", "get_daily_steps", "get_hrv_trend"]
RSS_READ_TOOLS = ["fetch_feed", "search_hn_top", "search_arxiv_papers"]

TRAVEL_HEALTH_ALLOWLISTS: dict[str, list[str]] = {
    "flights": FLIGHTS_READ_TOOLS,
    "strava": STRAVA_READ_TOOLS,
    "garmin": GARMIN_READ_TOOLS,
    "rss": RSS_READ_TOOLS,
}

__all__ = [
    "FLIGHTS_READ_TOOLS",
    "GARMIN_READ_TOOLS",
    "RSS_READ_TOOLS",
    "STRAVA_READ_TOOLS",
    "TRAVEL_HEALTH_ALLOWLISTS",
    "TravelHealthMCPBundle",
    "build_travel_health_bundle",
    "enforce_travel_health_tool_allowlist",
    "fetch_rss_feed_mock",
    "is_travel_health_tool_allowed",
    "read_garmin_health_mock",
    "read_strava_activities_mock",
    "search_flights_mock",
]


def is_travel_health_tool_allowed(server: str, tool_name: str) -> bool:
    return tool_name in TRAVEL_HEALTH_ALLOWLISTS.get(server.strip().lower(), [])


def enforce_travel_health_tool_allowlist(server: str, tool_name: str) -> None:
    if not is_travel_health_tool_allowed(server, tool_name):
        raise PermissionError(f"Tool '{tool_name}' is not in the Read-Only allowlist for '{server}'")


def _setting_or_env(settings: OpsAgentSettings, attr: str, env_key: str) -> str:
    return str(getattr(settings, attr, "") or os.getenv(env_key, "") or "").strip()


@dataclass
class TravelHealthMCPBundle:
    """Holds the 4 Phase 11C Travel, Health & Content Read-Only MCP clients."""

    flights: Any = None
    strava: Any = None
    garmin: Any = None
    rss: Any = None

    async def connect(self, stack: AsyncExitStack, settings: OpsAgentSettings) -> None:
        if not getattr(settings, "use_real_mcp", False):
            return
        from agno.tools.mcp import MCPTools

        env = dict(os.environ)
        cred_pairs = (
            ("amadeus_api_key", "AMADEUS_API_KEY"),
            ("amadeus_api_secret", "AMADEUS_API_SECRET"),
            ("strava_client_id", "STRAVA_CLIENT_ID"),
            ("strava_client_secret", "STRAVA_CLIENT_SECRET"),
        )
        for attr, env_key in cred_pairs:
            val = _setting_or_env(settings, attr, env_key)
            if val:
                env[env_key] = val

        stdio_specs = (
            ("flights", _setting_or_env(settings, "mcp_flights_cmd", "MCP_FLIGHTS_CMD"), FLIGHTS_READ_TOOLS),
            ("strava", _setting_or_env(settings, "mcp_strava_cmd", "MCP_STRAVA_CMD"), STRAVA_READ_TOOLS),
            ("garmin", _setting_or_env(settings, "mcp_garmin_cmd", "MCP_GARMIN_CMD"), GARMIN_READ_TOOLS),
            ("rss", _setting_or_env(settings, "mcp_rss_cmd", "MCP_RSS_CMD"), RSS_READ_TOOLS),
        )
        for attr, cmd, allowlist in stdio_specs:
            if not cmd:
                continue
            try:
                client = await stack.enter_async_context(
                    MCPTools(command=cmd, env=env, include_tools=allowlist, timeout_seconds=30)
                )
                setattr(self, attr, client)
            except Exception as exc:
                logger.warning("%s MCP unavailable (%s); using offline fallback", attr, exc)

    def active_servers(self) -> list[str]:
        return [name for name in TRAVEL_HEALTH_ALLOWLISTS if getattr(self, name) is not None]


def build_travel_health_bundle() -> TravelHealthMCPBundle:
    return TravelHealthMCPBundle()


# --- Deterministic In-Memory / Offline Read-Only Fallbacks ---


@budget_tool_output()
def search_flights_mock(
    origin: str = "TLV",
    destination: str = "ATH",
    departure_date: str = "2026-12-20",
    *,
    tool_name: str = "search_flights",
    raw_payload: str | None = None,
) -> str:
    enforce_travel_health_tool_allowlist("flights", tool_name)
    if raw_payload is not None:
        return wrap_untrusted_data(raw_payload, source="flights")
    payload = {
        "mode": "in_memory_fallback",
        "origin": origin.upper(),
        "destination": destination.upper(),
        "departure_date": departure_date,
        "offers": [
            {"carrier": "LY", "flight": "LY541", "price_usd": 215.0, "stops": 0, "duration_min": 125},
            {"carrier": "A3", "flight": "A3929", "price_usd": 198.0, "stops": 0, "duration_min": 130},
        ],
    }
    return wrap_untrusted_data(json.dumps(payload, ensure_ascii=False), source="flights")


@budget_tool_output()
def read_strava_activities_mock(
    limit: int = 5,
    *,
    tool_name: str = "get_recent_activities",
    raw_payload: str | None = None,
) -> str:
    enforce_travel_health_tool_allowlist("strava", tool_name)
    if raw_payload is not None:
        return wrap_untrusted_data(raw_payload, source="strava")
    activities = [
        {"id": "strava_901", "type": "Run", "distance_km": 8.4, "moving_time_min": 42, "avg_hr": 152},
        {"id": "strava_902", "type": "Ride", "distance_km": 24.0, "moving_time_min": 58, "avg_hr": 138},
    ][: max(1, int(limit))]
    payload = {"mode": "in_memory_fallback", "limit": limit, "activities": activities}
    return wrap_untrusted_data(json.dumps(payload, ensure_ascii=False), source="strava")


@budget_tool_output()
def read_garmin_health_mock(
    days: int = 7,
    *,
    tool_name: str = "get_sleep_summary",
    raw_payload: str | None = None,
) -> str:
    enforce_travel_health_tool_allowlist("garmin", tool_name)
    if raw_payload is not None:
        return wrap_untrusted_data(raw_payload, source="garmin")
    payload = {
        "mode": "in_memory_fallback",
        "days": max(1, int(days)),
        "sleep_score": 84,
        "sleep_hours": 7.4,
        "daily_steps": 9850,
        "hrv_ms": 62,
        "hrv_status": "balanced",
    }
    return wrap_untrusted_data(json.dumps(payload, ensure_ascii=False), source="garmin")


@budget_tool_output()
def fetch_rss_feed_mock(
    source_name: str = "hacker_news",
    query: str = "AI agents",
    limit: int = 5,
    *,
    tool_name: str = "fetch_feed",
    raw_payload: str | None = None,
) -> str:
    enforce_travel_health_tool_allowlist("rss", tool_name)
    if raw_payload is not None:
        return wrap_untrusted_data(raw_payload, source="rss")
    items = [
        {"title": f"Top {source_name} update on {query}", "url": "https://news.ycombinator.com/item?id=42001", "score": 312},
        {"title": f"arXiv digest: deterministic {query} guardrails", "url": "https://arxiv.org/abs/2612.01234", "score": 195},
    ][: max(1, int(limit))]
    payload = {"mode": "in_memory_fallback", "source": source_name, "query": query, "items": items}
    return wrap_untrusted_data(json.dumps(payload, ensure_ascii=False), source="rss")
