"""Read-Only MCP Gateway tool #51: preview_context_macro."""

from __future__ import annotations

from typing import Any

from services.notification_service.services.dispatcher import settings
from services.notification_service.services.macro_catalog import load_macro_catalog
from services.notification_service.services.macro_runner import preview_macro


def preview_context_macro(
    macro_name: str = "",
    tenant_id: str = "default",
) -> dict[str, Any]:
    """List available Context Macros or return a zero-side-effect dry-run preview (Read-Only)."""
    macros = load_macro_catalog(settings.macro_catalog_json)
    clean_name = (macro_name or "").strip().lower()
    if not clean_name:
        return {
            "ok": True,
            "mode": "list",
            "read_only": True,
            "tenant_id": tenant_id,
            "count": len(macros),
            "macros": [
                {
                    "name": m.name,
                    "description": m.description,
                    "step_count": len(m.steps),
                }
                for m in (macros[k] for k in sorted(macros))
            ],
        }
    report = preview_macro(clean_name, catalog=macros, requested_by="mcp_client", tenant_id=tenant_id)
    if report is None:
        return {
            "ok": False,
            "read_only": True,
            "error": "macro_not_found",
            "macro_name": clean_name,
            "available_macros": sorted(macros.keys()),
        }
    data = report.model_dump(mode="json")
    data["read_only"] = True
    return data
