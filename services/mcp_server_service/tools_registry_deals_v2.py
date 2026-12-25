"""Phase 33 MCP tool spec (il_deals_intelligence #75, 74 -> 75)."""

from typing import Any

from services.mcp_server_service.tools_deals_v2 import il_deals_intelligence

_ALL_ROLES: tuple[str, ...] = ("viewer", "operator", "developer", "admin")

DEALS_V2_TOOL_SPECS: dict[str, dict[str, Any]] = {
    "il_deals_intelligence": {
        "fn": il_deals_intelligence,
        "description": (
            "Israel Deals Hunter v2 intelligence (Read-Only, zero auto-purchase): "
            "30-day price history & chart (`price_history`), side-by-side comparison (`compare_products`), "
            "18% VAT import landed-cost calculator (`import_calculator`), curated hot deals (`hot_deals`), "
            "and SSRF-guarded store link extraction (`link_to_deals`)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["price_history", "compare_products", "import_calculator", "hot_deals", "link_to_deals"],
                    "default": "price_history",
                },
                "query": {"type": "string", "default": "", "maxLength": 160},
                "product_a": {"type": "string", "default": "", "maxLength": 120},
                "product_b": {"type": "string", "default": "", "maxLength": 120},
                "price_usd": {"type": "number", "default": 0.0, "minimum": 0.0},
                "shipping_usd": {"type": "number", "default": 0.0, "minimum": 0.0},
                "fx_rate": {"type": ["number", "null"], "default": None},
                "local_best_ils": {"type": ["number", "null"], "default": None},
                "category": {"type": "string", "default": "", "maxLength": 80},
                "limit": {"type": "integer", "default": 5, "minimum": 1, "maximum": 20},
                "days": {"type": "integer", "default": 30, "minimum": 1, "maximum": 365},
                "include_chart": {"type": "boolean", "default": False},
                "include_global": {"type": "boolean", "default": True},
                "url": {"type": "string", "default": "", "maxLength": 500},
                "tenant_id": {"type": "string", "default": "default", "maxLength": 64},
            },
            "required": ["action"],
        },
        "required_roles": _ALL_ROLES,
    },
}
