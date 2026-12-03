"""Redis-backed notification debouncer with clean in-memory fallback (60s aggregation window)."""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)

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
    seen_snippets: list[str] = []
    for idx, item in enumerate(items[:10], start=1):
        first_line = next((ln.strip() for ln in item.text.splitlines() if ln.strip()), item.text.strip())
        seen_snippets.append(f"{idx}. {first_line[:180]}")
    lines.extend(seen_snippets)
    if len(items) > 10:
        lines.append(f"… and {len(items) - 10} more similar alerts.")
    return "\n".join(lines)


class NotificationDebouncer:
    """Aggregates identical/similar alerts within a configurable time window (default 60s)."""

    def __init__(
        self,
        *,
        window_seconds: float = DEFAULT_DEBOUNCE_WINDOW_SECONDS,
        redis_url: str = "",
        redis_enabled: bool = False,
        redis_client: Any | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.window_seconds = max(0.0, float(window_seconds))
        self._clock = clock or time.monotonic
        self._buckets: dict[str, tuple[float, list[DebouncedAlertItem]]] = {}
        self._redis: Any | None = redis_client
        if self._redis is None and redis_enabled and redis_url:
            self._redis = self._connect_redis(redis_url)

    @staticmethod
    def _connect_redis(redis_url: str) -> Any | None:
        try:
            import redis  # type: ignore[import-not-found]

            client = redis.Redis.from_url(redis_url, decode_responses=True, socket_connect_timeout=1.5)
            client.ping()
            return client
        except Exception as exc:
            logger.debug("NotificationDebouncer falling back to in-memory store (Redis unavailable: %s)", exc)
            return None

    @property
    def backend(self) -> str:
        return "redis" if self._redis is not None else "memory"

    def record(
        self,
        *,
        debounce_key: str,
        text: str,
        event_type: str,
        title: str | None = None,
        action_id: str | None = None,
        channels: list[str] | None = None,
        include_edit: bool = False,
        dry_run_preview: str | dict[str, Any] | None = None,
        window_seconds: float | None = None,
    ) -> DebounceResult:
        """Record an alert into its debounce window bucket."""
        win = self.window_seconds if window_seconds is None else max(0.0, float(window_seconds))
        now = self._clock()
        item = DebouncedAlertItem(
            text=text,
            event_type=event_type,
            title=title,
            action_id=action_id,
            channels=channels,
            include_edit=include_edit,
            dry_run_preview=dry_run_preview,
            ts=now,
        )

        if self._redis is not None:
            try:
                rkey = f"{_REDIS_KEY_PREFIX}{debounce_key}"
                serialized = json.dumps(
                    {
                        "text": item.text,
                        "event_type": item.event_type,
                        "title": item.title,
                        "action_id": item.action_id,
                        "channels": item.channels,
                        "include_edit": item.include_edit,
                        "dry_run_preview": item.dry_run_preview,
                        "ts": item.ts,
                    }
                )
                count = int(self._redis.rpush(rkey, serialized))
                if count == 1:
                    self._redis.expire(rkey, max(1, int(win) + 5))
                if debounce_key not in self._buckets:
                    self._buckets[debounce_key] = (now + win, [item])
                else:
                    self._buckets[debounce_key][1].append(item)
                return DebounceResult(
                    debounce_key=debounce_key,
                    count=count,
                    is_first=(count == 1),
                    window_expires_at=self._buckets[debounce_key][0],
                    backend="redis",
                )
            except Exception as exc:
                logger.warning("Redis debounce write failed; using in-memory fallback: %s", exc)

        existing = self._buckets.get(debounce_key)
        if existing is None:
            expires_at = now + win
            self._buckets[debounce_key] = (expires_at, [item])
            return DebounceResult(
                debounce_key=debounce_key,
                count=1,
                is_first=True,
                window_expires_at=expires_at,
                backend="memory",
            )
        expires_at, items = existing
        items.append(item)
        return DebounceResult(
            debounce_key=debounce_key,
            count=len(items),
            is_first=False,
            window_expires_at=expires_at,
            backend="memory",
        )

    def _pop_items(self, debounce_key: str) -> list[DebouncedAlertItem]:
        entry = self._buckets.pop(debounce_key, None)
        mem_items = entry[1] if entry else []
        if self._redis is not None:
            try:
                rkey = f"{_REDIS_KEY_PREFIX}{debounce_key}"
                raw_list = self._redis.lrange(rkey, 0, -1)
                self._redis.delete(rkey)
                if raw_list:
                    parsed: list[DebouncedAlertItem] = []
                    for raw in raw_list:
                        d = json.loads(raw)
                        parsed.append(DebouncedAlertItem(**d))
                    return parsed
            except Exception as exc:
                logger.warning("Redis debounce pop failed; using in-memory items: %s", exc)
        return mem_items

    def _build_consolidated(self, debounce_key: str, items: list[DebouncedAlertItem]) -> ConsolidatedAlert:
        first = items[0]
        last = items[-1]
        base_title = first.title or "Alert"
        title = base_title if len(items) == 1 else f"{base_title} ({len(items)} consolidated)"
        return ConsolidatedAlert(
            debounce_key=debounce_key,
            event_type=first.event_type,
            title=title,
            text=_format_consolidated_text(debounce_key, items, self.window_seconds),
            count=len(items),
            action_id=last.action_id,
            channels=first.channels,
            include_edit=any(i.include_edit for i in items),
            dry_run_preview=last.dry_run_preview,
            items=items,
        )

    def flush_key(self, debounce_key: str, *, force: bool = False) -> ConsolidatedAlert | None:
        """Flush a single debounce key if its window has elapsed (or force=True)."""
        entry = self._buckets.get(debounce_key)
        if entry is None:
            return None
        expires_at, _ = entry
        if not force and self._clock() < expires_at:
            return None
        items = self._pop_items(debounce_key)
        if not items:
            return None
        return self._build_consolidated(debounce_key, items)

    def flush_due(self, *, force: bool = False) -> list[ConsolidatedAlert]:
        """Flush all keys whose debounce window has elapsed (or all keys if force=True)."""
        now = self._clock()
        due_keys = [
            key
            for key, (expires_at, _) in list(self._buckets.items())
            if force or now >= expires_at
        ]
        alerts: list[ConsolidatedAlert] = []
        for key in due_keys:
            consolidated = self.flush_key(key, force=True)
            if consolidated is not None:
                alerts.append(consolidated)
        return alerts

    def pending_count(self, debounce_key: str | None = None) -> int:
        if debounce_key is not None:
            entry = self._buckets.get(debounce_key)
            return len(entry[1]) if entry else 0
        return sum(len(items) for _, items in self._buckets.values())

    def clear(self) -> None:
        self._buckets.clear()
