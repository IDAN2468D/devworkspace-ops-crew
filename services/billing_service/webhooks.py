"""Signed HMAC-SHA256 idempotent billing webhook processor (Phase 35C)."""

from __future__ import annotations

import hashlib
import hmac
import logging
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from services.billing_service.config import BillingSettings
from services.billing_service.entitlements import EntitlementStore
from shared.events_topics_phase35 import TOPIC_SAAS_PLAN_UPDATED
from shared.schemas_phase35_billing import (
    BillingStatus,
    BillingWebhookEvent,
    BillingWebhookResult,
    PlanTier,
)
from shared.schemas_phase35_subs import mask_pan

logger = logging.getLogger(__name__)
_WEBHOOK_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS billing_webhook_events (
    event_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    applied_plan TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_billing_webhooks_tenant ON billing_webhook_events(tenant_id);
"""
_REDACT_KEYS = frozenset({"card", "pan", "card_number", "cvv", "cvc", "number", "expiry", "token"})


def verify_webhook_signature(raw_body: bytes, signature: str, secret: str) -> bool:
    """Verify HMAC-SHA256 webhook signature using constant-time comparison."""
    if not secret or not signature:
        return False
    provided = signature.strip()
    if provided.lower().startswith("sha256="):
        provided = provided[7:].strip()
    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, provided.lower())


def sanitize_billing_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Strip raw card/PAN fields and mask stray card numbers before logging or emitting."""
    cleaned: dict[str, Any] = {}
    for key, val in (payload or {}).items():
        if key.lower() in _REDACT_KEYS:
            continue
        cleaned[key] = mask_pan(val) if isinstance(val, str) else val
    return cleaned


class WebhookLedger:
    """SQLite idempotency ledger keyed by event_id (never stores raw card data)."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        self._explicit_path = str(db_path) if db_path is not None else None
        self._lock = threading.Lock()
        self._mem_conn: sqlite3.Connection | None = None
        if self._explicit_path == ":memory:":
            conn = sqlite3.connect(":memory:", check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.executescript(_WEBHOOK_SCHEMA_SQL)
            conn.commit()
            self._mem_conn = conn

    @contextmanager
    def _connect(self, fallback_path: str) -> Iterator[sqlite3.Connection]:
        if self._mem_conn is not None:
            yield self._mem_conn
            return
        raw = self._explicit_path or fallback_path
        Path(raw).parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(raw, timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.executescript(_WEBHOOK_SCHEMA_SQL)
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def record_if_new(
        self, event_id: str, tenant_id: str, event_type: str, applied_plan: str | None, fallback_path: str,
    ) -> bool:
        """Insert event_id if unseen; return True when newly inserted, False if duplicate."""
        now = datetime.now(UTC).isoformat()
        with self._lock, self._connect(fallback_path) as conn:
            cur = conn.execute(
                "INSERT OR IGNORE INTO billing_webhook_events "
                "(event_id, tenant_id, event_type, applied_plan, created_at) VALUES (?, ?, ?, ?, ?)",
                (event_id, tenant_id, event_type, applied_plan, now),
            )
            conn.commit()
            return cur.rowcount > 0


DEFAULT_WEBHOOK_LEDGER = WebhookLedger()


def _resolve_transition(event: BillingWebhookEvent) -> tuple[PlanTier | None, BillingStatus]:
    ev = event.event_type.strip().lower()
    if ev == "customer.subscription.deleted":
        return ("free", "canceled")
    if ev == "invoice.payment_failed":
        return (None, "past_due")
    if ev in {"invoice.paid", "customer.subscription.updated", "plan.updated"} and event.plan_tier:
        return (event.plan_tier, "active")
    return (None, "active")


async def _emit_safe(bus: Any, topic: str, payload: dict[str, Any], key: str) -> None:
    if bus is None:
        return
    try:
        await bus.publish(topic, topic, sanitize_billing_payload(payload), key=key)
    except Exception as exc:
        logger.warning("Kafka emit skipped for %s: %s", topic, exc)


async def process_billing_webhook(
    raw_body: bytes,
    signature: str,
    event: BillingWebhookEvent,
    store: EntitlementStore,
    cfg: BillingSettings,
    ledger: WebhookLedger | None = None,
    bus: Any = None,
) -> BillingWebhookResult:
    """Verify HMAC-SHA256, deduplicate by event_id, apply tier transition, and emit Kafka event."""
    if cfg.billing_require_signature or signature:
        if not verify_webhook_signature(raw_body, signature, cfg.billing_webhook_secret):
            return BillingWebhookResult(
                ok=False, event_id=event.event_id, event_type=event.event_type,
                tenant_id=event.tenant_id, status_code=401, error_code="INVALID_SIGNATURE",
            )
    target_plan, status = _resolve_transition(event)
    w_ledger = ledger or DEFAULT_WEBHOOK_LEDGER
    is_new = w_ledger.record_if_new(
        event.event_id, event.tenant_id, event.event_type, target_plan, store.db_path(),
    )
    if not is_new:
        return BillingWebhookResult(
            ok=True, event_id=event.event_id, event_type=event.event_type,
            tenant_id=event.tenant_id, duplicate=True, applied_plan=target_plan, status_code=200,
        )
    applied_plan: PlanTier | None = None
    if target_plan is not None:
        ent = store.set_plan_tier(event.tenant_id, target_plan, status=status)
        applied_plan = ent.plan_tier
        await _emit_safe(
            bus, TOPIC_SAAS_PLAN_UPDATED,
            {"tenant_id": ent.tenant_id, "plan_tier": ent.plan_tier, "status": status, "event_id": event.event_id},
            key=ent.tenant_id,
        )
    return BillingWebhookResult(
        ok=True, event_id=event.event_id, event_type=event.event_type,
        tenant_id=event.tenant_id, duplicate=False, applied_plan=applied_plan, status_code=200,
    )
