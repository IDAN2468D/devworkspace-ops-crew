"""Tenant-isolated Memory Conflict Inbox engine (Phase 26)."""

from __future__ import annotations

import logging
import threading
from datetime import UTC, datetime
from typing import Any

from shared.events_topics import TOPIC_MEMORY_CONFLICT_RESOLVED
from shared.schemas_memory_conflicts import (
    ConflictDecision,
    MemoryConflictDigest,
    MemoryConflictItem,
)

logger = logging.getLogger(__name__)


class MemoryConflictInbox:
    """Thread-safe tenant-isolated inbox for open and resolved memory conflicts."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._items: dict[str, MemoryConflictItem] = {}

    def register_conflict(self, item: MemoryConflictItem) -> MemoryConflictItem:
        with self._lock:
            self._items[item.conflict_id] = item
            return item.model_copy(deep=True)

    def list_conflicts(
        self,
        tenant_id: str = "default",
        *,
        include_resolved: bool = False,
    ) -> MemoryConflictDigest:
        with self._lock:
            scoped = [c for c in self._items.values() if c.tenant_id == tenant_id]
        open_items = [c.model_copy(deep=True) for c in scoped if c.status == "open"]
        resolved_count = sum(1 for c in scoped if c.status == "resolved")
        selected = [c.model_copy(deep=True) for c in scoped] if include_resolved else open_items
        return MemoryConflictDigest(
            ok=True,
            tenant_id=tenant_id,
            open_count=len(open_items),
            resolved_count=resolved_count,
            conflicts=selected,
        )

    def resolve_conflict(
        self,
        conflict_id: str,
        *,
        decision: ConflictDecision,
        tenant_id: str = "default",
        role: str = "admin",
        requested_by: str = "user",
        event_bus: Any | None = None,
    ) -> tuple[MemoryConflictItem | None, str | None]:
        """Resolve a conflict inside `tenant_id`; returns `(item, error_code)`."""
        norm_role = (role or "viewer").strip().lower()
        if decision == "forget" and norm_role != "admin":
            return None, "FORBIDDEN_ADMIN_ONLY"
        if decision in ("keep_new", "keep_old") and norm_role not in ("admin", "developer", "operator"):
            return None, "FORBIDDEN_ROLE"

        with self._lock:
            item = self._items.get(conflict_id)
            if item is None or item.tenant_id != tenant_id:
                return None, "NOT_FOUND"
            item.status = "resolved"
            item.resolution = decision
            item.resolved_at = datetime.now(UTC)
            updated = item.model_copy(deep=True)

        meta_payload = {
            "conflict_id": updated.conflict_id,
            "tenant_id": updated.tenant_id,
            "decision": decision,
            "category": updated.category,
            "subject_key": updated.subject_key,
            "requested_by": requested_by,
            "resolved_at": updated.resolved_at.isoformat() if updated.resolved_at else "",
        }
        if event_bus is not None and hasattr(event_bus, "append"):
            event_bus.append({"topic": TOPIC_MEMORY_CONFLICT_RESOLVED, "payload": meta_payload})
        logger.info("topic=%s conflict=%s decision=%s tenant=%s", TOPIC_MEMORY_CONFLICT_RESOLVED, conflict_id, decision, tenant_id)
        return updated, None

    def reset(self) -> None:
        with self._lock:
            self._items.clear()


DEFAULT_CONFLICT_INBOX = MemoryConflictInbox()
