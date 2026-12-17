"""Phase 9.3 Event-Driven Kafka Swarm Router with 60s Redis/Memory Debounce & Guardrails."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from collections.abc import Awaitable, Callable
from typing import Any

from services.ops_agent_service.guardrails import UNTRUSTED_DATA_SYSTEM_RULE, AgentGuardrails
from shared.events import (
    TOPIC_DLQ,
    TOPIC_FINANCE_CASHFLOW_ANOMALY,
    TOPIC_MARKET_THRESHOLD_BREACHED,
    TOPIC_WEBHOOK_GITHUB_RECEIVED,
    TOPIC_WEBHOOK_GMAIL_RECEIVED,
    KafkaEventBus,
)
from shared.events_ext import TOPIC_SRE_ALERT_RECEIVED
from shared.schemas import DomainEvent

logger = logging.getLogger(__name__)
DEFAULT_DEBOUNCE_SECONDS = 60

SWARM_TOPIC_ROUTES: dict[str, tuple[str, str]] = {
    TOPIC_WEBHOOK_GMAIL_RECEIVED: ("WorkspaceOpsAgent", "gmail"),
    TOPIC_WEBHOOK_GITHUB_RECEIVED: ("PRReviewAgent", "github"),
    TOPIC_MARKET_THRESHOLD_BREACHED: ("MarketAndPortfolioWatcherAgent", "market_news"),
    TOPIC_FINANCE_CASHFLOW_ANOMALY: ("ExpenseAndCashflowAnalystAgent", "finance"),
    TOPIC_DLQ: ("IncidentSREAgent", "ops_dlq"),
    TOPIC_SRE_ALERT_RECEIVED: ("IncidentSREAgent", "sre_alert"),
}

SwarmDispatchFn = Callable[[dict[str, Any], dict[str, str]], Awaitable[dict[str, Any]]]


class SwarmEventDebouncer:
    """60s event debouncer backed by Redis SET NX EX with automatic in-memory fallback."""

    def __init__(
        self,
        *,
        window_seconds: int | None = None,
        redis_url: str = "redis://redis:6379/0",
        redis_enabled: bool = False,
        clock: Callable[[], float] | None = None,
    ) -> None:
        env_window = int(os.getenv("EVENT_SWARM_DEBOUNCE_SECONDS", str(DEFAULT_DEBOUNCE_SECONDS)))
        self.window_seconds = max(1, window_seconds if window_seconds is not None else env_window)
        self._clock = clock or time.monotonic
        self._redis: Any = None
        self._seen: dict[str, float] = {}
        if redis_enabled:
            self._connect_redis(redis_url)

    def _connect_redis(self, redis_url: str) -> None:
        try:
            import redis

            client = redis.Redis.from_url(redis_url, decode_responses=True)
            client.ping()
            self._redis = client
        except Exception as exc:
            logger.warning("Redis debounce unavailable (%s); using in-memory fallback", exc)
            self._redis = None

    @property
    def backend(self) -> str:
        return "redis" if self._redis is not None else "memory"

    def should_process(self, debounce_key: str) -> bool:
        """Return True on first event within window_seconds; False for duplicates."""
        if self._redis is not None:
            try:
                return bool(
                    self._redis.set(f"ops:swarm:debounce:{debounce_key}", "1", nx=True, ex=self.window_seconds)
                )
            except Exception as exc:
                logger.warning("Redis debounce error (%s); falling back to memory", exc)
                self._redis = None

        now = self._clock()
        last_seen = self._seen.get(debounce_key)
        if last_seen is not None and (now - last_seen) < self.window_seconds:
            return False
        self._seen[debounce_key] = now
        return True


def _build_debounce_key(topic: str, tenant_id: str, payload: dict[str, Any]) -> str:
    for field in ("dedupe_key", "symbol", "pr_number", "message_id", "thread_id", "period", "id"):
        val = payload.get(field)
        if val is not None and str(val).strip():
            return f"{tenant_id}:{topic}:{val}"
    svc = payload.get("service_name") or payload.get("service") or payload.get("original_topic")
    if svc is not None and str(svc).strip():
        sub = payload.get("alert_name") or payload.get("alertname") or ""
        suffix = f"{svc}:{sub}" if str(sub).strip() else str(svc)
        return f"{tenant_id}:{topic}:{suffix}"
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:16]
    return f"{tenant_id}:{topic}:{digest}"


class EventSwarmRouter:
    """Subscribes to live Kafka topics and routes debounced, sanitized payloads to read-only agents."""

    def __init__(
        self,
        *,
        debouncer: SwarmEventDebouncer | None = None,
        guardrails: AgentGuardrails | None = None,
        dispatch_fn: SwarmDispatchFn | None = None,
    ) -> None:
        self.debouncer = debouncer or SwarmEventDebouncer()
        self.guardrails = guardrails or AgentGuardrails()
        self._dispatch_fn = dispatch_fn
        self.dispatched_events: list[dict[str, Any]] = []

    def register(self, event_bus: KafkaEventBus) -> None:
        """Subscribe this router to all supported live Phase 9 Kafka swarm topics."""
        event_bus.subscribe_local(list(SWARM_TOPIC_ROUTES.keys()), self.handle_event)

    async def handle_event(self, topic: str, event: DomainEvent | dict[str, Any]) -> dict[str, Any]:
        """Debounce, wrap untrusted data, propagate X-Tenant-ID, and route read-only to agent."""
        route = SWARM_TOPIC_ROUTES.get(topic)
        if route is None:
            return {"status": "ignored", "topic": topic}
        agent_name, source = route

        raw = event.model_dump(mode="python") if isinstance(event, DomainEvent) else dict(event)
        payload = raw.get("payload") if isinstance(raw.get("payload"), dict) else raw
        tenant_id = str(payload.get("tenant_id") or raw.get("tenant_id") or "default").strip() or "default"
        trace_id = str(raw.get("trace_id") or payload.get("trace_id") or "")

        debounce_key = _build_debounce_key(topic, tenant_id, payload)
        if not self.debouncer.should_process(debounce_key):
            return {
                "status": "debounced",
                "topic": topic,
                "tenant_id": tenant_id,
                "agent_name": agent_name,
                "debounce_key": debounce_key,
            }

        raw_text = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
        guard_decision = self.guardrails.check_untrusted_data(raw_text, source=source)
        if not guard_decision.allowed:
            return {
                "status": "blocked_by_guardrail",
                "topic": topic,
                "tenant_id": tenant_id,
                "agent_name": agent_name,
                "reason": guard_decision.reason,
            }

        headers = {"X-Tenant-ID": tenant_id}
        dispatch_payload: dict[str, Any] = {
            "topic": topic,
            "agent_name": agent_name,
            "tenant_id": tenant_id,
            "trace_id": trace_id,
            "read_only": True,
            "auto_approve": False,
            "wrapped_input": guard_decision.sanitized_text,
            "system_rule": UNTRUSTED_DATA_SYSTEM_RULE,
            "source": source,
        }
        if self._dispatch_fn is not None:
            dispatch_result = await self._dispatch_fn(dispatch_payload, headers)
        else:
            dispatch_result = {"status": "routed", **dispatch_payload, "headers": headers}
        self.dispatched_events.append({"payload": dispatch_payload, "headers": headers, "result": dispatch_result})
        return dispatch_result
