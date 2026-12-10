"""Dataclass models and text consolidation helpers for NotificationDebouncer."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

DEFAULT_DEBOUNCE_WINDOW_SECONDS = 60.0
_REDIS_KEY_PREFIX = "notif:debounce:"


@dataclass
class DebouncedAlertItem:
    text: str
    event_type: str
    title: str | None = None
    action_id: str | None = None
    channels: list[str] | None = None
    include_edit: bool = False
    dry_run_preview: str | dict[str, Any] | None = None
    ts: float = 0.0


@dataclass
class DebounceResult:
    debounce_key: str
    count: int
    is_first: bool
    window_expires_at: float
    backend: str  # "redis" | "memory"


@dataclass
class ConsolidatedAlert:
    debounce_key: str
    event_type: str
    title: str | None
    text: str
    count: int
    action_id: str | None = None
    channels: list[str] | None = None
    include_edit: bool = False
    dry_run_preview: str | dict[str, Any] | None = None
    items: list[DebouncedAlertItem] = field(default_factory=list)


def _format_consolidated_text(
    debounce_key: str,
    items: list[DebouncedAlertItem],
    window_seconds: float,
) -> str:
    if len(items) == 1:
        return items[0].text
    window_int = int(round(window_seconds))
    lines = [
        f"🔔 **Consolidated Alert ({len(items)} events in {window_int}s)**",
        f"• Group: `{debounce_key}`",
        "",
    ]
    for idx, item in enumerate(items[:10], start=1):
        first_line = next((ln.strip() for ln in item.text.splitlines() if ln.strip()), item.text.strip())
        lines.append(f"{idx}. {first_line[:180]}")
    if len(items) > 10:
        lines.append(f"… and {len(items) - 10} more similar alerts.")
    return "\n".join(lines)
