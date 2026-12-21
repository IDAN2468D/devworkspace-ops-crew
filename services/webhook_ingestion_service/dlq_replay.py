"""ops.dlq listing and governed replay with audit trail (Phase 19)."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

import httpx

from shared.events import KafkaEventBus
from shared.events_topics import TOPIC_DLQ, TOPIC_WEBHOOK_DLQ_REPLAYED, TOPIC_WEBHOOK_RECEIVED
from shared.schemas import DomainEvent
from shared.schemas_phase19 import DLQEventRecord, DLQReplayRequest, DLQReplayResult

logger = logging.getLogger(__name__)


def _parse_timestamp(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value
    if isinstance(value, str) and value.strip():
        try:
            iso = value[:-1] + "+00:00" if value.endswith("Z") else value
            parsed = datetime.fromisoformat(iso)
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
        except ValueError:
            pass
    return datetime.now(UTC)


def _infer_provider(payload: dict[str, Any], orig_payload: dict[str, Any]) -> str:
    for candidate in (
        orig_payload.get("provider"),
        payload.get("provider"),
        orig_payload.get("trigger_source"),
        payload.get("source_service"),
    ):
        if candidate and str(candidate).strip():
            return str(candidate).strip().lower()
    topic = str(payload.get("original_topic") or "").lower()
    return next((name for name in ("github", "gmail", "alertmanager", "whatsapp") if name in topic), "unknown")


class DLQReplayManager:
    """Tracks ops.dlq records (local bus + optional audit_service) and replays with audit trail."""

    def __init__(
        self,
        event_bus: KafkaEventBus,
        *,
        audit_service_url: str = "http://audit-service:8009",
        timeout_seconds: float = 3.0,
    ) -> None:
        self.event_bus = event_bus
        self.audit_service_url = audit_service_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self._records: dict[str, DLQEventRecord] = {}
        self._audit_trail: list[dict[str, Any]] = []

    @property
    def audit_trail(self) -> list[dict[str, Any]]:
        return list(self._audit_trail)

    def record_dlq_event(self, record: DLQEventRecord) -> DLQEventRecord:
        """Register or preserve an existing DLQ record by event_id."""
        if record.event_id not in self._records:
            self._records[record.event_id] = record
        return self._records[record.event_id]

    def ingest_from_domain_event(self, event: DomainEvent | dict[str, Any]) -> DLQEventRecord:
        """Convert a Kafka ops.dlq DomainEvent (or audit trace dict) into DLQEventRecord."""
        raw = event.model_dump(mode="python") if isinstance(event, DomainEvent) else dict(event)
        payload = raw.get("payload") if isinstance(raw.get("payload"), dict) else {}
        orig_payload = payload.get("original_payload") if isinstance(payload.get("original_payload"), dict) else {}
        event_id = str(raw.get("event_id") or payload.get("original_event_id") or "").strip() or "dlq-unknown"
        record = DLQEventRecord(
            event_id=event_id,
            original_topic=str(payload.get("original_topic") or TOPIC_WEBHOOK_RECEIVED),
            original_event_id=str(payload.get("original_event_id") or ""),
            provider=_infer_provider(payload, orig_payload),
            error=str(payload.get("error") or ""),
            attempts=max(1, int(payload.get("attempts") or 1)),
            tenant_id=str(raw.get("tenant_id") or payload.get("tenant_id") or orig_payload.get("tenant_id") or "default"),
            created_at=_parse_timestamp(raw.get("timestamp")),
            original_payload=orig_payload,
        )
        return self.record_dlq_event(record)

    def _sync_local_bus(self) -> None:
        for ev in self.event_bus.dlq_events:
            self.ingest_from_domain_event(ev)

    async def _sync_from_audit_service(self, *, tenant_id: str | None, limit: int) -> None:
        if not self.audit_service_url:
            return
        headers = {"X-Tenant-ID": tenant_id} if tenant_id else {}
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                resp = await client.get(
                    f"{self.audit_service_url}/api/v1/audit/traces",
                    params={"event_type": TOPIC_DLQ, "limit": limit},
                    headers=headers,
                )
            if resp.status_code != 200:
                return
            body = resp.json()
            events = body.get("events") if isinstance(body, dict) else []
            for item in events if isinstance(events, list) else []:
                if isinstance(item, dict):
                    self.ingest_from_domain_event(item)
        except Exception as exc:
            logger.debug("audit_service DLQ sync skipped (%s); serving cached/local DLQ", exc)

    async def list_events(
        self,
        *,
        provider: str | None = None,
        tenant_id: str | None = None,
        include_replayed: bool = True,
        limit: int = 50,
        sync_remote: bool = True,
    ) -> list[DLQEventRecord]:
        """List ops.dlq records merged from local bus, cache, and optional audit_service."""
        self._sync_local_bus()
        if sync_remote:
            await self._sync_from_audit_service(tenant_id=tenant_id, limit=limit)
        items = list(self._records.values())
        if provider:
            target = provider.strip().lower()
            items = [r for r in items if r.provider.lower() == target]
        if tenant_id:
            items = [r for r in items if r.tenant_id == tenant_id]
        if not include_replayed:
            items = [r for r in items if not r.replayed]
        items.sort(key=lambda r: r.created_at, reverse=True)
        return items[: max(1, limit)]

    async def replay_event(self, event_id: str, request: DLQReplayRequest) -> DLQReplayResult:
        """Replay a DLQ event to its target topic and emit an audit trail event."""
        self._sync_local_bus()
        record = self._records.get(event_id)
        if record is None:
            return DLQReplayResult(
                event_id=event_id, status="not_found", target_topic=request.target_topic or "",
                requested_by=request.requested_by, reason=request.reason,
            )
        target_topic = (request.target_topic or record.original_topic or TOPIC_WEBHOOK_RECEIVED).strip()
        if record.replayed:
            return DLQReplayResult(
                event_id=event_id, status="already_replayed", target_topic=target_topic,
                requested_by=request.requested_by, reason=request.reason,
                replayed_at=record.replayed_at or datetime.now(UTC),
            )
        if request.dry_run:
            return DLQReplayResult(
                event_id=event_id, status="dry_run", target_topic=target_topic,
                requested_by=request.requested_by, reason=request.reason,
            )

        now = datetime.now(UTC)
        replayed_payload = {
            **record.original_payload, "dlq_replayed": True, "dlq_event_id": event_id,
            "replay_reason": request.reason, "replayed_by": request.requested_by,
            "tenant_id": request.tenant_id or record.tenant_id,
        }
        replayed_ev = await self.event_bus.publish(
            topic=target_topic, event_type=target_topic, payload=replayed_payload, key=event_id,
        )
        record.replayed, record.replayed_at, record.replayed_by = True, now, request.requested_by

        audit_payload = {
            "dlq_event_id": event_id, "original_topic": record.original_topic,
            "target_topic": target_topic, "provider": record.provider,
            "replayed_event_id": replayed_ev.event_id, "requested_by": request.requested_by,
            "reason": request.reason, "tenant_id": request.tenant_id or record.tenant_id,
            "hitl_approval_id": request.hitl_approval_id, "replayed_at": now.isoformat(),
        }
        audit_ev = await self.event_bus.publish(
            topic=TOPIC_WEBHOOK_DLQ_REPLAYED, event_type=TOPIC_WEBHOOK_DLQ_REPLAYED,
            payload=audit_payload, key=event_id,
        )
        self._audit_trail.append({**audit_payload, "audit_event_id": audit_ev.event_id})
        return DLQReplayResult(
            event_id=event_id, status="replayed", target_topic=target_topic,
            replayed_event_id=replayed_ev.event_id, audit_event_id=audit_ev.event_id,
            requested_by=request.requested_by, reason=request.reason, replayed_at=now,
        )
