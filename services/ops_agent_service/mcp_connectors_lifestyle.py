"""Phase 8 Extended Creative, Sales & Lifestyle Read-Only MCP connectors (9 servers)."""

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
from services.ops_agent_service.weather_mcp_bridge import patch_tomorrow_io_entrypoints

logger = logging.getLogger(__name__)

# Strict Read-Only allowlists (agents CANNOT bypass HITL via MCP write tools)
CANVA_READ_TOOLS = ["search-designs", "read-design", "list-brand-kits", "list-folder-items", "search-folders"]
HUBSPOT_READ_TOOLS = ["get_user_details", "search_crm_objects", "get_crm_object"]
ZAPIER_READ_TOOLS = ["list_actions", "search_actions", "get_run_history"]
AIRTABLE_READ_TOOLS = ["list_bases", "list_tables", "describe_table", "list_records", "search_records"]
GMAPS_READ_TOOLS = ["maps_directions", "maps_distance_matrix", "maps_search_places", "maps_place_details"]
AIRBNB_READ_TOOLS = ["airbnb_search", "airbnb_listing_details"]
WEATHER_READ_TOOLS = [
    "tio_mcp_apps_show_upcoming", "tio_mcp_apps_show_summary", "tio_mcp_apps_show_current_6",
    "tio_mcp_apps_show_aqi_mini", "tio_mcp_apps_show_aqi_6", "tio_mcp_apps_show_aqi_pollen",
    "tio_mcp_apps_show_aqi_pollutant", "tio_mcp_apps_show_fire", "tio_mcp_apps_list_widgets",
]
SPOTIFY_READ_TOOLS = [
    "spotify_get_playback_state", "spotify_search", "spotify_get_playlists",
    "spotify_get_recently_played", "spotify_get_playlist", "spotify_get_devices",
]
OBSIDIAN_READ_TOOLS = ["search_notes", "read_note", "list_notes"]

LIFESTYLE_ALLOWLISTS: dict[str, list[str]] = {
    "canva": CANVA_READ_TOOLS,
    "hubspot": HUBSPOT_READ_TOOLS,
    "zapier": ZAPIER_READ_TOOLS,
    "airtable": AIRTABLE_READ_TOOLS,
    "gmaps": GMAPS_READ_TOOLS,
    "airbnb": AIRBNB_READ_TOOLS,
    "weather": WEATHER_READ_TOOLS,
    "spotify": SPOTIFY_READ_TOOLS,
    "obsidian": OBSIDIAN_READ_TOOLS,
}


@dataclass
class LifestyleMCPBundle:
    """Holds the 9 Extended Creative, Sales & Lifestyle Read-Only MCP clients."""

    canva: Any = None
    hubspot: Any = None
    zapier: Any = None
    airtable: Any = None
    gmaps: Any = None
    airbnb: Any = None
    weather: Any = None
    spotify: Any = None
    obsidian: Any = None

    async def connect(self, stack: AsyncExitStack, settings: OpsAgentSettings) -> None:
        if not settings.use_real_mcp:
            return
        from agno.tools.mcp import MCPTools

        http_specs = (
            ("canva", settings.mcp_canva_url, CANVA_READ_TOOLS),
            ("weather", settings.mcp_weather_url, WEATHER_READ_TOOLS),
            ("hubspot", os.getenv("MCP_HUBSPOT_URL", ""), HUBSPOT_READ_TOOLS),
            ("zapier", os.getenv("MCP_ZAPIER_URL", ""), ZAPIER_READ_TOOLS),
        )
        for attr, url, allowlist in http_specs:
            if not url:
                continue
            try:
                client = await stack.enter_async_context(
                    MCPTools(url=url, transport="streamable-http", include_tools=allowlist)
                )
                if attr == "weather":
                    patch_tomorrow_io_entrypoints(client, url)
                setattr(self, attr, client)
            except Exception as exc:
                logger.warning("%s MCP unavailable (%s); using offline fallback", attr, exc)

        stdio_specs = (
            ("canva", settings.mcp_canva_cmd if self.canva is None else "", CANVA_READ_TOOLS),
            ("airbnb", settings.mcp_airbnb_cmd, AIRBNB_READ_TOOLS),
            ("weather", settings.mcp_weather_cmd if self.weather is None else "", WEATHER_READ_TOOLS),
            ("spotify", settings.mcp_spotify_cmd, SPOTIFY_READ_TOOLS),
            ("airtable", os.getenv("MCP_AIRTABLE_CMD", ""), AIRTABLE_READ_TOOLS),
            ("gmaps", os.getenv("MCP_GMAPS_CMD", ""), GMAPS_READ_TOOLS),
            ("obsidian", os.getenv("MCP_OBSIDIAN_CMD", ""), OBSIDIAN_READ_TOOLS),
        )
        env = dict(os.environ)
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
        return [name for name in LIFESTYLE_ALLOWLISTS if getattr(self, name) is not None]


# --- Deterministic In-Memory / Offline Read-Only Fallbacks ---


def read_canva_designs_mock(query: str = "") -> str:
    return json.dumps(
        {"mode": "in_memory_fallback", "query": query, "designs": [{"id": "cnv_01", "title": "Q4 Pitch Deck", "brand_kit": "OpsCrew Primary"}]},
        ensure_ascii=False,
    )


def read_hubspot_deals_mock(stage: str = "closing_this_month") -> str:
    return json.dumps(
        {"mode": "in_memory_fallback", "stage": stage, "deals": [{"id": "hs_501", "name": "Initech Annual", "amount": 24000, "next_step": ""}]},
        ensure_ascii=False,
    )


def read_zapier_actions_mock(query: str = "") -> str:
    raw = json.dumps(
        {"mode": "in_memory_fallback", "query": query, "actions": [{"id": "zap_01", "name": "Create Invoice in External ERP"}]},
        ensure_ascii=False,
    )
    return wrap_untrusted_data(raw, source="zapier")


def read_airtable_records_mock(table: str = "Deals") -> str:
    return json.dumps(
        {"mode": "in_memory_fallback", "table": table, "records": [{"id": "rec_01", "fields": {"Name": "Initech", "Status": "Active"}}]},
        ensure_ascii=False,
    )


def read_gmaps_directions_mock(origin: str, destination: str) -> str:
    return json.dumps(
        {"mode": "in_memory_fallback", "origin": origin, "destination": destination, "duration_minutes": 28, "distance_km": 12.4, "traffic": "moderate"},
        ensure_ascii=False,
    )


@budget_tool_output()
def airbnb_search_mock(location: str, max_price: float = 900.0, raw_payload: str | None = None) -> str:
    if raw_payload is not None:
        return raw_payload
    return json.dumps(
        {
            "mode": "in_memory_fallback",
            "location": location,
            "listings": [
                {"name": f"Central Loft {location}", "nightly_price": min(650.0, max_price), "currency": "ILS", "distance_to_center_km": 0.8, "url": "https://airbnb.com/rooms/1001"},
                {"name": f"Sea View Suite {location}", "nightly_price": min(820.0, max_price), "currency": "ILS", "distance_to_center_km": 1.6, "url": "https://airbnb.com/rooms/1002"},
            ],
        },
        ensure_ascii=False,
    )


def read_weather_forecast_mock(location: str = "Tel Aviv") -> str:
    return json.dumps(
        {"mode": "in_memory_fallback", "location": location, "temp_c": 22, "condition": "Partly Cloudy", "rain_chance_pct": 10},
        ensure_ascii=False,
    )


def read_spotify_playlists_mock(mood: str = "deep_work") -> str:
    return json.dumps(
        {"mode": "in_memory_fallback", "mood": mood, "playlists": [{"id": "sp_focus_01", "name": "Deep Focus Instrumental"}]},
        ensure_ascii=False,
    )


def read_obsidian_notes_mock(query: str = "") -> str:
    return json.dumps(
        {"mode": "in_memory_fallback", "query": query, "notes": [{"path": "Study/Architecture.md", "title": "Architecture Notes"}]},
        ensure_ascii=False,
    )
