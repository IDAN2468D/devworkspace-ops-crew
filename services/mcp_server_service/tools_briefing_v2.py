"""Read-Only MCP Gateway tool #52: generate_proactive_briefing."""

from __future__ import annotations

from typing import Any

from services.notification_service.services.briefing_v2_aggregator import (
    DEFAULT_CITY,
    SourceProvider,
    build_proactive_briefing,
)
from shared.schemas_briefing_v2 import BriefingMode

_ALLOWED_MODES = frozenset({"morning", "drive"})


async def generate_proactive_briefing(
    mode: str = "morning",
    city: str = DEFAULT_CITY,
    tenant_id: str = "default",
    *,
    providers: dict[str, SourceProvider] | None = None,
) -> dict[str, Any]:
    """Generate a Read-Only proactive morning or drive briefing report (zero side effects)."""
    clean_mode = str(mode or "morning").strip().lower()
    if clean_mode not in _ALLOWED_MODES:
        return {
            "ok": False,
            "read_only": True,
            "error": "invalid_mode",
            "mode": clean_mode,
            "allowed_modes": sorted(_ALLOWED_MODES),
        }
    typed_mode: BriefingMode = "drive" if clean_mode == "drive" else "morning"
    report = await build_proactive_briefing(mode=typed_mode, city=city, providers=providers)
    data = report.model_dump(mode="json")
    data["tenant_id"] = tenant_id
    data["read_only"] = True
    return data
