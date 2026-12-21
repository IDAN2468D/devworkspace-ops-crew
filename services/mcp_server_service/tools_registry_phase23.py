"""Phase 23 MCP tool specifications (4 Read-Only Israel Life-Ops tools; 45 -> 49, +Phase 24 -> 50)."""

from typing import Any

from services.mcp_server_service.tools_israel_lifeops import (
    il_compare_grocery_prices,
    il_find_restaurant_tables,
    il_track_package,
    il_transit_next_departures,
)
from services.mcp_server_service.tools_registry_phase24 import PHASE24_TOOL_SPECS

_RO_ROLES: tuple[str, ...] = ("viewer", "developer", "admin")


def _spec(fn: Any, description: str, props: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {
        "fn": fn,
        "description": description,
        "inputSchema": {"type": "object", "properties": props, "required": required},
        "required_roles": _RO_ROLES,
    }


PHASE23_TOOL_SPECS: dict[str, dict[str, Any]] = {
    "il_transit_next_departures": _spec(
        il_transit_next_departures,
        "Fetch next Israel Railways / GTFS bus departures wrapped in <untrusted_data> (Read-Only)",
        {
            "origin": {"type": "string"},
            "destination": {"type": "string", "default": ""},
            "line": {"type": "string"},
            "mode": {"type": "string", "enum": ["any", "rail", "bus"], "default": "any"},
            "limit": {"type": "integer", "default": 5, "minimum": 1, "maximum": 20},
        }, ["origin"],
    ),
    "il_track_package": _spec(
        il_track_package,
        "Track Israel Post or courier parcel status wrapped in <untrusted_data> (Read-Only)",
        {
            "tracking_number": {"type": "string"},
            "carrier": {"type": "string", "enum": ["auto", "israel_post", "cheetah", "dhl", "fedex", "boxit"], "default": "auto"},
        }, ["tracking_number"],
    ),
    "il_find_restaurant_tables": _spec(
        il_find_restaurant_tables,
        "Search Ontopo table availability returning safe https booking links only (Read-Only, no auto-booking)",
        {
            "city": {"type": "string", "default": "Tel Aviv"},
            "cuisine": {"type": "string"},
            "party_size": {"type": "integer", "default": 2, "minimum": 1, "maximum": 20},
            "date": {"type": "string", "default": ""},
            "time": {"type": "string", "default": "20:00"},
            "limit": {"type": "integer", "default": 5, "minimum": 1, "maximum": 20},
        }, [],
    ),
    "il_compare_grocery_prices": _spec(
        il_compare_grocery_prices,
        "Compare Israeli supermarket basket prices by city and chain wrapped in <untrusted_data> (Read-Only)",
        {
            "items": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 30},
            "city": {"type": "string", "default": "Rishon LeZion"},
            "chains": {"type": "array", "items": {"type": "string"}},
        }, ["items"],
    ),
    **PHASE24_TOOL_SPECS,
}
