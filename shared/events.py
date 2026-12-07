import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from shared.schemas import DomainEvent
from shared.tracing import extract_traceparent, inject_kafka_trace_headers, traceparent_ctx

logger = logging.getLogger(__name__)

# Canonical Kafka topics across DevWorkspace Ops Crew microservices
TOPIC_OPS_RUN_COMPLETED = "ops.run.completed"
TOPIC_HITL_ACTION_REQUESTED = "hitl.action.requested"
TOPIC_HITL_ACTION_DECIDED = "hitl.action.decided"
TOPIC_HITL_ACTION_EXPIRED = "hitl.action.expired"
TOPIC_HITL_ACTION_UNDONE = "hitl.action.undone"
TOPIC_RAG_DOCUMENT_INGESTED = "rag.document.ingested"
TOPIC_RAG_DOCUMENTS_UPDATED = "rag.documents.updated"
TOPIC_AUTH_USER_AUTHENTICATED = "auth.user.authenticated"
TOPIC_SCHEDULER_JOB_EXECUTED = "scheduler.job.executed"
TOPIC_WEBHOOK_GITHUB_RECEIVED = "webhook.github.received"
TOPIC_WEBHOOK_GMAIL_RECEIVED = "webhook.gmail.received"
TOPIC_NOTIFICATION_SENT = "notification.sent"
TOPIC_CI_DIAGNOSIS_READY = "ci.diagnosis.ready"
TOPIC_SRE_INCIDENT_DIAGNOSED = "sre.incident.diagnosed"
TOPIC_SECURITY_CVE_VERIFIED = "security.cve.verified"
TOPIC_FINOPS_ANOMALY_DETECTED = "finops.anomaly.detected"
TOPIC_SPEC_DRIFT_DETECTED = "spec.drift.detected"
TOPIC_A2A_TASK_UPDATED = "a2a.task.updated"
TOPIC_LIFEOPS_BRIEF_READY = "lifeops.brief.ready"
TOPIC_FINANCE_RECEIPT_FLAGGED = "finance.receipt.flagged"
TOPIC_CRM_FOLLOWUP_DUE = "crm.followup.due"
TOPIC_COMMUTE_ALERT_READY = "commute.alert.ready"
TOPIC_MARKET_THRESHOLD_BREACHED = "market.threshold.breached"
TOPIC_FINANCE_CASHFLOW_ANOMALY = "finance.cashflow.anomaly"
TOPIC_HITL_FEEDBACK_DISTILLED = "hitl.feedback.distilled"
TOPIC_OPS_VOICE_BRIEFING_READY = "ops.voice.briefing.ready"
TOPIC_DLQ = "ops.dlq"

ALL_TOPICS = [
    TOPIC_OPS_RUN_COMPLETED,
    TOPIC_HITL_ACTION_REQUESTED,
    TOPIC_HITL_ACTION_DECIDED,
    TOPIC_HITL_ACTION_EXPIRED,
    TOPIC_HITL_ACTION_UNDONE,
    TOPIC_RAG_DOCUMENT_INGESTED,
    TOPIC_RAG_DOCUMENTS_UPDATED,
    TOPIC_AUTH_USER_AUTHENTICATED,
    TOPIC_SCHEDULER_JOB_EXECUTED,
    TOPIC_WEBHOOK_GITHUB_RECEIVED,
    TOPIC_WEBHOOK_GMAIL_RECEIVED,
    TOPIC_NOTIFICATION_SENT,
    TOPIC_CI_DIAGNOSIS_READY,
    TOPIC_SRE_INCIDENT_DIAGNOSED,
    TOPIC_SECURITY_CVE_VERIFIED,
    TOPIC_FINOPS_ANOMALY_DETECTED,
    TOPIC_SPEC_DRIFT_DETECTED,
    TOPIC_A2A_TASK_UPDATED,
    TOPIC_LIFEOPS_BRIEF_READY,
    TOPIC_FINANCE_RECEIPT_FLAGGED,
    TOPIC_CRM_FOLLOWUP_DUE,
    TOPIC_COMMUTE_ALERT_READY,
    TOPIC_MARKET_THRESHOLD_BREACHED,
    TOPIC_FINANCE_CASHFLOW_ANOMALY,
    TOPIC_HITL_FEEDBACK_DISTILLED,
    TOPIC_OPS_VOICE_BRIEFING_READY,
]

EventHandler = Callable[[str, DomainEvent], Awaitable[None]]


class KafkaEventBus:
    """Async Kafka event bus backed by aiokafka with graceful in-memory fallback and DLQ retries."""

    def __init__(
        self,
        service_name: str,
        bootstrap_servers: str = "kafka:9092",
        enabled: bool = False,
        max_retries: int = 3,
        retry_backoff_seconds: float = 0.01,
    ) -> None:
        self.service_name = service_name
        self.bootstrap_servers = bootstrap_servers
        self.enabled = enabled
        self.max_retries = max_retries
        self.retry_backoff_seconds = retry_backoff_seconds
        self._producer: Any = None
        self._consumer: Any = None
        self._consumer_task: asyncio.Task[None] | None = None
        self.published_events: list[tuple[str, DomainEvent]] = []
        self.published_headers: list[tuple[str, list[tuple[str, bytes]]]] = []
        self.dlq_events: list[DomainEvent] = []
        self._local_subscribers: dict[str, list[EventHandler]] = {}

    def subscribe_local(self, topics: list[str], handler: EventHandler) -> None:
        """Register an in-process subscriber (used in tests or when KAFKA_ENABLED=false)."""
        for topic in topics:
            self._local_subscribers.setdefault(topic, []).append(handler)

    async def start_producer(self) -> None:
        if not self.enabled:
            return
        try:
            from aiokafka import AIOKafkaProducer

            self._producer = AIOKafkaProducer(
                bootstrap_servers=self.bootstrap_servers,
                value_serializer=lambda v: json.dumps(v, default=str).encode("utf-8"),
                key_serializer=lambda k: k.encode("utf-8") if k else None,
            )
            await self._producer.start()
            logger.info("Kafka producer connected (%s) for %s", self.bootstrap_servers, self.service_name)
        except Exception as exc:
            logger.warning("Kafka producer unavailable (%s); falling back to local mode", exc)
            self._producer = None

    async def publish(
        self,
        topic: str,
        event_type: str,
        payload: dict[str, Any],
        key: str | None = None,
        headers: list[tuple[str, bytes]] | None = None,
    ) -> DomainEvent:
        event = DomainEvent(
            event_type=event_type,
            source_service=self.service_name,
            payload=payload,
        )
        kafka_headers = inject_kafka_trace_headers(headers)
        self.published_events.append((topic, event))
        self.published_headers.append((topic, kafka_headers))

        if self._producer is not None:
            try:
                await self._producer.send_and_wait(
                    topic,
                    value=event.model_dump(mode="json"),
                    key=key or event.event_id,
                    headers=kafka_headers,
                )
            except Exception as exc:
                logger.warning("Failed publishing Kafka event to %s: %s", topic, exc)

        for handler in self._local_subscribers.get(topic, []):
            await self._dispatch_with_retry(topic, event, handler, headers=kafka_headers)

        return event

    async def _dispatch_with_retry(
        self,
        topic: str,
        event: DomainEvent,
        handler: EventHandler,
        headers: list[tuple[str, bytes]] | None = None,
    ) -> None:
        max_attempts = max(1, self.max_retries)
        last_exc: Exception | None = None
        incoming_tp = extract_traceparent(headers)
        if not incoming_tp and isinstance(event.payload, dict):
            raw_tp = event.payload.get("traceparent")
            if isinstance(raw_tp, str):
                incoming_tp = extract_traceparent({"traceparent": raw_tp})
        token = traceparent_ctx.set(incoming_tp) if incoming_tp else None
        try:
            for attempt in range(1, max_attempts + 1):
                try:
                    await handler(topic, event)
                    return
                except Exception as exc:
                    last_exc = exc
                    logger.warning(
                        "Handler failed on topic=%s event_id=%s (attempt %d/%d): %s",
                        topic,
                        event.event_id,
                        attempt,
                        max_attempts,
                        exc,
                    )
                    if attempt < max_attempts and self.retry_backoff_seconds > 0:
                        await asyncio.sleep(self.retry_backoff_seconds * attempt)
        finally:
            if token is not None:
                traceparent_ctx.reset(token)

        dlq_event = DomainEvent(
            event_type=TOPIC_DLQ,
            source_service=self.service_name,
            payload={
                "original_topic": topic,
                "original_event_id": event.event_id,
                "error": str(last_exc) if last_exc is not None else "Unknown error",
                "attempts": max_attempts,
                "original_payload": event.payload,
            },
        )
        self.dlq_events.append(dlq_event)
        logger.error(
            "Routed event_id=%s from topic=%s to DLQ (%s) after %d attempts",
            event.event_id,
            topic,
            TOPIC_DLQ,
            max_attempts,
        )

        if self._producer is not None:
            try:
                await self._producer.send_and_wait(
                    TOPIC_DLQ,
                    value=dlq_event.model_dump(mode="json"),
                    key=event.event_id,
                    headers=inject_kafka_trace_headers(headers),
                )
            except Exception as exc:
                logger.warning("Failed publishing DLQ event to %s: %s", TOPIC_DLQ, exc)

    async def start_consumer(
        self,
        topics: list[str],
        group_id: str,
        handler: EventHandler,
    ) -> None:
        self.subscribe_local(topics, handler)
        if not self.enabled:
            return
        try:
            from aiokafka import AIOKafkaConsumer

            self._consumer = AIOKafkaConsumer(
                *topics,
                bootstrap_servers=self.bootstrap_servers,
                group_id=group_id,
                auto_offset_reset="earliest",
                value_deserializer=lambda v: json.loads(v.decode("utf-8")),
            )
            await self._consumer.start()
            self._consumer_task = asyncio.create_task(self._consume_loop(handler))
            logger.info(
                "Kafka consumer started for %s on topics=%s group=%s",
                self.service_name,
                topics,
                group_id,
            )
        except Exception as exc:
            logger.warning("Kafka consumer unavailable (%s); running without broker", exc)
            self._consumer = None

    async def _consume_loop(self, handler: EventHandler) -> None:
        assert self._consumer is not None
        try:
            async for msg in self._consumer:
                try:
                    event = DomainEvent.model_validate(msg.value)
                except Exception as exc:
                    logger.exception("Error deserializing Kafka message on %s: %s", msg.topic, exc)
                    continue
                msg_headers = list(getattr(msg, "headers", None) or [])
                await self._dispatch_with_retry(msg.topic, event, handler, headers=msg_headers)
        except asyncio.CancelledError:
            pass

    async def stop(self) -> None:
        if self._consumer_task is not None:
            self._consumer_task.cancel()
            try:
                await self._consumer_task
            except asyncio.CancelledError:
                pass
            self._consumer_task = None
        if self._consumer is not None:
            await self._consumer.stop()
            self._consumer = None
        if self._producer is not None:
            await self._producer.stop()
            self._producer = None
