"""Verified read-only HTTPS federation preset catalog for mcp_meta_broker (#87)."""

from __future__ import annotations

import json
from copy import deepcopy
from typing import Any

from shared.schemas_phase48b_oref import (
    FORBIDDEN,
    MCP_BROKER_REGISTER_ACTION,
    OREF_V4_DISCLAIMER,
    OREF_V4_PRESET_NOT_FOUND,
    OREF_V4_TENANT_REQUIRED,
    OrefV4Error,
    wrap_untrusted_oref_v4a,
)

OREF_FEDERATION_PRESETS: dict[str, dict[str, Any]] = {
    "miklat_mcp": {
        "preset_id": "miklat_mcp", "name": "Miklat-MCP",
        "repo_url": "https://github.com/danielrosehill/Miklat-MCP",
        "data_repo_url": "https://github.com/danielrosehill/Miklat-MCP-Data",
        "upstream_transport": "streamable_http", "broker_transport": "streamable_http", "read_only": True,
        "summary_he": "מקלטים ציבוריים ב-GeoJSON: נגישות, קיבולת, קומה עמוקה ואזור התרעה",
        "capabilities": ["geojson_shelters", "accessibility", "capacity", "deepest_floor", "alert_zone"],
    },
    "pikud_a_oref_mcp": {
        "preset_id": "pikud_a_oref_mcp", "name": "pikud-a-oref-mcp",
        "repo_url": "https://github.com/LeonMelamud/pikud-a-oref-mcp", "data_repo_url": None,
        "upstream_transport": "sse_pubsub", "broker_transport": "streamable_http", "read_only": True,
        "summary_he": "FastMCP מבוסס SSE Pub-Sub עם Fuzzy Matching עברי כגיבוי",
        "capabilities": ["sse_pubsub", "hebrew_fuzzy_matching", "redundancy_feed"],
    },
    "red_alert_stack_mcp": {
        "preset_id": "red_alert_stack_mcp", "name": "Red-Alert-Monitoring-Stack",
        "repo_url": "https://github.com/danielrosehill/Red-Alert-Monitoring-Stack", "data_repo_url": None,
        "upstream_transport": "streamable_http", "broker_transport": "streamable_http", "read_only": True,
        "summary_he": "Streamable HTTP MCP עם get_sample_payloads ל-Evals וגשר MQTT/HA",
        "capabilities": ["streamable_http", "get_sample_payloads", "mqtt_ha_bridge", "eval_fixtures"],
    },
}


def list_federation_presets() -> list[dict[str, Any]]:
    """Return deep copies of all verified read-only federation presets."""
    return [deepcopy(p) for p in OREF_FEDERATION_PRESETS.values()]


def get_federation_preset(preset_id: str) -> dict[str, Any]:
    """Lookup preset by ID or raise OrefV4Error(404, OREF_V4_PRESET_NOT_FOUND)."""
    key = (preset_id or "").strip().lower()
    preset = OREF_FEDERATION_PRESETS.get(key)
    if preset is None:
        raise OrefV4Error(
            f"{OREF_V4_PRESET_NOT_FOUND}: unknown federation preset '{key}'.",
            code=OREF_V4_PRESET_NOT_FOUND, status_code=404,
        )
    return deepcopy(preset)


def build_preset_registration_proposal(
    preset_id: str,
    *,
    endpoint_url: str | None = None,
    caller_role: str = "viewer",
    tenant_id: str = "default",
) -> dict[str, Any]:
    """Build HITL v2 CRITICAL registration proposal for mcp_meta_broker (#87)."""
    preset = get_federation_preset(preset_id)
    tenant = (tenant_id or "").strip()
    if not tenant:
        raise OrefV4Error(f"{OREF_V4_TENANT_REQUIRED}: non-empty tenant_id is required.", code=OREF_V4_TENANT_REQUIRED, status_code=400)
    if (caller_role or "").strip().lower() != "admin":
        raise OrefV4Error(f"{FORBIDDEN}: federation registration proposal requires admin role.", code=FORBIDDEN, status_code=403)
    validated_url: str | None = None
    if endpoint_url is not None and str(endpoint_url).strip():
        from services.mcp_server_service.mcp_broker_guard import validate_upstream_endpoint
        from shared.schemas_phase41_mcp_broker import McpBrokerError

        try:
            validated_url = validate_upstream_endpoint(str(endpoint_url), transport="streamable_http")
        except McpBrokerError as exc:
            raise OrefV4Error(str(exc), code=exc.code, status_code=403) from exc

    preview = {
        "server_id": preset["preset_id"], "name": preset["name"], "repo_url": preset["repo_url"],
        "endpoint_url": validated_url, "read_only": True,
        "summary_he": f"הצעת רישום שרת MCP חיצוני לקריאה בלבד: {preset['name']} ({preset['summary_he']})",
    }
    return {
        "ok": True, "read_only": True, "executed_write": False, "message": "pending_hitl",
        "preset_id": preset["preset_id"], "tenant_id": tenant, "endpoint_url": validated_url,
        "hitl_action_type": MCP_BROKER_REGISTER_ACTION, "risk_level": "CRITICAL",
        "ttl_seconds": 600, "allow_auto_approve": False, "preset": preset, "dry_run_preview": preview,
        "untrusted_data": wrap_untrusted_oref_v4a(json.dumps(preview, ensure_ascii=False)),
        "safety_disclaimer": OREF_V4_DISCLAIMER,
    }


__all__ = ["OREF_FEDERATION_PRESETS", "build_preset_registration_proposal", "get_federation_preset", "list_federation_presets"]
