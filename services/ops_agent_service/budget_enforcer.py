"""Per-tenant and per-run token budget enforcer with Redis sliding window & auto-downgrade."""

from __future__ import annotations

import logging
import os
import time
from collections import deque
from collections.abc import Callable
from typing import Any

from shared.events_topics import TOPIC_BUDGET_THRESHOLD_BREACHED
from shared.observability import InMemoryMetricsRegistry
from shared.schemas_phase17 import TenantBudgetDecision

logger = logging.getLogger(__name__)

DOWNGRADE_MODEL = "gemini-3.5-flash-lite"
DOWNGRADE_THRESHOLD_PCT = 75.0
DAILY_WINDOW_SECONDS = 86_400
RUN_WINDOW_SECONDS = 3_600
METRIC_UTIL = "ops_tenant_budget_utilization_ratio"
METRIC_DOWNGRADES = "ops_budget_downgrades_total"
METRIC_HALTS = "ops_budget_halts_total"


class TenantBudgetHaltedError(RuntimeError):
    """Raised when a tenant or run hits >=100% of its token hard cap."""

    def __init__(self, decision: TenantBudgetDecision, hitl_request: dict[str, Any]) -> None:
        self.decision = decision
        self.hitl_request = hitl_request
        super().__init__(
            f"Token budget halted for tenant='{decision.tenant_id}' run='{decision.run_id}' "
            f"({decision.usage_pct:.1f}% used; HITL budget_cap_expansion required)."
        )


class TokenBudgetEnforcer:
    """Enforces daily per-tenant and per-run token hard caps with 75% downgrade & 100% halt."""

    def __init__(
        self,
        *,
        tenant_daily_cap: int | None = None,
        run_token_cap: int | None = None,
        downgrade_threshold_pct: float = DOWNGRADE_THRESHOLD_PCT,
        downgrade_model: str = DOWNGRADE_MODEL,
        redis_enabled: bool = False,
        redis_url: str = "redis://redis:6379/0",
        registry: InMemoryMetricsRegistry | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.tenant_daily_cap = max(1, int(tenant_daily_cap or os.getenv("TENANT_DAILY_TOKEN_CAP", "500000")))
        self.run_token_cap = max(1, int(run_token_cap or os.getenv("RUN_TOKEN_CAP", "50000")))
        self.downgrade_threshold_pct = float(downgrade_threshold_pct)
        self.downgrade_model = downgrade_model
        self.redis_enabled = redis_enabled
        self.redis_url = redis_url
        self.registry = registry
        self._clock = clock
        self._redis: Any = None
        self._windows: dict[str, deque[tuple[float, int]]] = {}
        self.emitted_events: list[tuple[str, dict[str, Any]]] = []
        self.hitl_requests: list[dict[str, Any]] = []

    def reset(self) -> None:
        self._windows.clear()
        self.emitted_events.clear()
        self.hitl_requests.clear()

    def _daily_key(self, tenant_id: str) -> str:
        return f"budget:{tenant_id or 'default'}:daily"

    def _run_key(self, run_id: str) -> str:
        return f"budget:run:{run_id or 'default'}"

    def _get_redis(self) -> Any:
        if self.redis_enabled and self._redis is None:
            try:
                import redis  # optional sync redis client

                self._redis = redis.from_url(self.redis_url, decode_responses=True)
            except Exception as exc:
                logger.warning("Redis unavailable for budget enforcer (%s); using memory fallback", exc)
        return self._redis if self.redis_enabled else None

    def _prune_and_sum(self, key: str, window_seconds: int) -> int:
        now = self._clock()
        cutoff = now - window_seconds
        client = self._get_redis()
        if client is not None:
            try:
                client.zremrangebyscore(key, 0, cutoff)
                entries = client.zrange(key, 0, -1)
                return sum(int(str(item).split(":", 1)[1]) for item in entries if ":" in str(item))
            except Exception as exc:
                logger.warning("Redis budget read failed (%s); falling back to memory", exc)
        buf = self._windows.setdefault(key, deque())
        while buf and buf[0][0] <= cutoff:
            buf.popleft()
        return sum(tok for _, tok in buf)

    def _add_tokens(self, key: str, tokens: int, window_seconds: int) -> None:
        amt = max(0, int(tokens))
        if amt == 0:
            return
        now = self._clock()
        client = self._get_redis()
        if client is not None:
            try:
                member = f"{now:.6f}:{amt}"
                pipe = client.pipeline()
                pipe.zadd(key, {member: now})
                pipe.expire(key, window_seconds + 1)
                pipe.execute()
                return
            except Exception as exc:
                logger.warning("Redis budget write failed (%s); falling back to memory", exc)
        self._windows.setdefault(key, deque()).append((now, amt))

    def record_usage(self, tenant_id: str, run_id: str, tokens: int) -> None:
        """Record consumed tokens in both daily tenant and per-run sliding windows."""
        self._add_tokens(self._daily_key(tenant_id), tokens, DAILY_WINDOW_SECONDS)
        self._add_tokens(self._run_key(run_id), tokens, RUN_WINDOW_SECONDS)
        if self.registry is not None:
            daily_used = self._prune_and_sum(self._daily_key(tenant_id), DAILY_WINDOW_SECONDS)
            ratio = min(1.5, daily_used / float(self.tenant_daily_cap))
            self.registry.set_gauge(
                METRIC_UTIL, "Tenant daily token budget utilization ratio.",
                {"tenant_id": tenant_id or "default"}, ratio,
            )

    def evaluate_budget(
        self,
        tenant_id: str,
        run_id: str,
        estimated_tokens: int = 0,
        *,
        active_model: str = "gemini-3.5-flash",
    ) -> TenantBudgetDecision:
        """Return allow (<75%), downgrade (75..99% -> flash-lite), or halt (>=100% + HITL)."""
        tid, rid = tenant_id or "default", run_id or "default"
        daily_used = self._prune_and_sum(self._daily_key(tid), DAILY_WINDOW_SECONDS)
        run_used = self._prune_and_sum(self._run_key(rid), RUN_WINDOW_SECONDS)
        est = max(0, int(estimated_tokens))
        daily_pct = ((daily_used + est) / float(self.tenant_daily_cap)) * 100.0
        run_pct = ((run_used + est) / float(self.run_token_cap)) * 100.0
        usage_pct = round(max(daily_pct, run_pct), 2)
        remaining = max(0, min(self.tenant_daily_cap - daily_used, self.run_token_cap - run_used))

        if self.registry is not None:
            self.registry.set_gauge(
                METRIC_UTIL, "Tenant daily token budget utilization ratio.",
                {"tenant_id": tid}, min(2.0, usage_pct / 100.0),
            )

        if usage_pct >= 100.0:
            decision = TenantBudgetDecision(
                tenant_id=tid, run_id=rid, usage_pct=usage_pct,
                action="halt", active_model=self.downgrade_model, remaining_tokens=remaining,
            )
            if self.registry is not None:
                self.registry.inc_counter(METRIC_HALTS, "Total runs halted due to token budget hard cap.", {"tenant_id": tid})
            self.emitted_events.append((TOPIC_BUDGET_THRESHOLD_BREACHED, decision.model_dump(mode="json")))
            self.hitl_requests.append({
                "action_type": "budget_cap_expansion", "risk_level": "HIGH", "allow_auto_approve": False,
                "ttl_seconds": 1800, "payload": {"tenant_id": tid, "run_id": rid, "usage_pct": usage_pct},
            })
            return decision

        if usage_pct >= self.downgrade_threshold_pct:
            decision = TenantBudgetDecision(
                tenant_id=tid, run_id=rid, usage_pct=usage_pct,
                action="downgrade", active_model=self.downgrade_model, remaining_tokens=remaining,
            )
            if self.registry is not None:
                self.registry.inc_counter(METRIC_DOWNGRADES, "Total automatic model downgrades due to token budget.", {"tenant_id": tid})
            self.emitted_events.append((TOPIC_BUDGET_THRESHOLD_BREACHED, decision.model_dump(mode="json")))
            return decision

        return TenantBudgetDecision(
            tenant_id=tid, run_id=rid, usage_pct=usage_pct,
            action="allow", active_model=active_model, remaining_tokens=remaining,
        )
