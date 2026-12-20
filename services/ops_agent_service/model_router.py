import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

import httpx

from services.ops_agent_service.budget_enforcer import TenantBudgetHaltedError, TokenBudgetEnforcer
from services.ops_agent_service.model_router_cache import (  # noqa: F401
    ModelRouterOptimizer,
    TenantBudgetExceededError,
)
from shared.observability import InMemoryMetricsRegistry

logger = logging.getLogger(__name__)
DEFAULT_FALLBACK_MODELS: tuple[str, ...] = ("gemini-3.5-flash-lite", "gemini-3.5-flash")
LIGHT_COMPLEXITY_MODELS: tuple[str, ...] = ("gemini-3.5-flash-lite", "gemini-3.5-flash")
COMPLEX_COMPLEXITY_MODELS: tuple[str, ...] = ("gemini-2.5-pro", "gemini-3.5-flash", "gemini-3.5-flash-lite")


class TaskComplexity(StrEnum):
    LIGHT = "light"
    STANDARD = "standard"
    COMPLEX = "complex"
class ModelRoutingExhaustedError(RuntimeError):
    """Raised when all configured models and retries fail with retryable errors."""
@dataclass
class RoutedModelResult:
    content: str
    model_used: str
    attempts: int
    fallbacks: int = 0
    backoff_delays: list[float] = field(default_factory=list)
    context_cache_id: str | None = None
    context_cache_hit: bool = False


@dataclass
class _CircuitRecord:
    failure_timestamps: list[float] = field(default_factory=list)
    open_until: float = 0.0


def is_rate_limit_text(text: str) -> bool:
    """Detect Gemini 429 RESOURCE_EXHAUSTED payloads returned inline by Agno."""
    lo = text.lower()
    return "resource_exhausted" in lo or ('"code": 429' in lo and "quota" in lo) or "rate limit exceeded" in lo


def classify_inline_error_text(text: str) -> str | None:
    """Detect inline Gemini 429/5xx/UNAVAILABLE JSON error payloads returned as text by Agno."""
    if is_rate_limit_text(text):
        return "http_429"
    lo = text.lower()
    if '"error"' not in lo and not text.lstrip().startswith("{"):
        return None
    if any(k in lo for k in ('"code": 503', '"status": "unavailable"', "experiencing high demand", "overloaded", "service unavailable")):
        return "http_503"
    return "http_5xx" if any(k in lo for k in ('"code": 500', '"code": 502', '"code": 504', '"status": "internal"')) else None


def classify_retryable_exception(exc: BaseException) -> str | None:
    """Return a short reason string if exc is a 429/5xx/Timeout/404-unavailable error, else None."""
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError, httpx.TimeoutException)):
        return "timeout"
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        return "http_429" if code == 429 else ("http_404" if code == 404 else (f"http_{code}" if 500 <= code < 600 else None))
    msg = str(exc).lower()
    if any(k in msg for k in ("429", "resource_exhausted", "rate limit", "quota")):
        return "http_429"
    if "no longer available" in msg or ("not_found" in msg and "models/" in msg):
        return "http_404"
    if "timeout" in msg or "timed out" in msg:
        return "timeout"
    return "http_5xx" if any(c in msg for c in ("500", "502", "503", "504", "server error", "service unavailable")) else None


class ModelRouter:
    """Multi-model fallback router with Circuit Breaker, EWMA Latency failover, Context Cache & Budget."""

    def __init__(
        self, models: list[str] | tuple[str, ...] | None = None, *,
        max_retries_per_model: int = 2, base_backoff_seconds: float = 0.5, max_backoff_seconds: float = 8.0,
        failure_threshold: int = 3, failure_window_seconds: float = 60.0, cooldown_seconds: float = 120.0,
        service_name: str = "ops-agent-service", registry: InMemoryMetricsRegistry | None = None,
        sleep_fn: Callable[[float], Awaitable[None]] = asyncio.sleep, clock: Callable[[], float] = time.monotonic,
        optimizer: ModelRouterOptimizer | None = None, budget_enforcer: TokenBudgetEnforcer | None = None,
    ) -> None:
        raw_models = list(models) if models else list(DEFAULT_FALLBACK_MODELS)
        self.models = list(dict.fromkeys(m.strip() for m in raw_models if m.strip())) or list(DEFAULT_FALLBACK_MODELS)
        self.max_retries_per_model, self.failure_threshold = max(1, int(max_retries_per_model)), max(1, int(failure_threshold))
        self.base_backoff_seconds = max(0.0, float(base_backoff_seconds))
        self.max_backoff_seconds = max(self.base_backoff_seconds, float(max_backoff_seconds))
        self.failure_window_seconds, self.cooldown_seconds = max(1.0, float(failure_window_seconds)), max(1.0, float(cooldown_seconds))
        self.service_name, self.registry, self._sleep, self._clock = service_name, registry, sleep_fn, clock
        self.optimizer, self._circuits, self.budget_enforcer = optimizer or ModelRouterOptimizer(clock=clock), {}, budget_enforcer

    def is_circuit_open(self, model_id: str) -> bool:
        rec = self._circuits.get(model_id)
        return rec is not None and self._clock() < rec.open_until

    def _record_success(self, model_id: str) -> None:
        self._circuits[model_id] = _CircuitRecord()

    def _record_failure(self, model_id: str, reason: str) -> bool:
        now = self._clock()
        rec = self._circuits.setdefault(model_id, _CircuitRecord())
        rec.failure_timestamps = [ts for ts in rec.failure_timestamps if ts >= now - self.failure_window_seconds]
        rec.failure_timestamps.append(now)
        if len(rec.failure_timestamps) >= self.failure_threshold:
            rec.open_until = now + self.cooldown_seconds
            rec.failure_timestamps.clear()
            if self.registry is not None:
                self.registry.inc_counter("agent_model_circuit_open_total", "Total times a model circuit breaker opened.", {"service": self.service_name, "model": model_id, "reason": reason}, 1.0)
            logger.warning("Circuit opened for model '%s' for %.0fs (%s)", model_id, self.cooldown_seconds, reason)
            return True
        return False

    def select_models(self, complexity: TaskComplexity | str | None = None) -> list[str]:
        if complexity is None:
            return self.optimizer.prioritize_models(list(self.models))
        resolved = TaskComplexity(str(complexity).strip().lower())
        base = list(LIGHT_COMPLEXITY_MODELS) if resolved is TaskComplexity.LIGHT else (list(COMPLEX_COMPLEXITY_MODELS) if resolved is TaskComplexity.COMPLEX else list(self.models))
        return self.optimizer.prioritize_models(base)

    def _record_fallback(self, from_model: str, to_model: str, reason: str) -> None:
        if self.registry is not None:
            self.registry.inc_counter("agent_model_fallbacks_total", "Total number of model fallback transitions after 429 or timeout.", {"service": self.service_name, "from_model": from_model, "to_model": to_model, "reason": reason}, 1.0)

    def _compute_backoff(self, retry_index: int) -> float:
        return min(self.max_backoff_seconds, self.base_backoff_seconds * (2**retry_index))

    async def execute(
        self, invoke: Callable[[str], Awaitable[Any]], *,
        complexity: TaskComplexity | str | None = None, tenant_id: str | None = None,
        estimated_cost_usd: float = 0.0, system_prompt: str | None = None, apply_budget: bool = False,
        run_id: str = "default", estimated_tokens: int = 0,
    ) -> RoutedModelResult:
        """Execute an async model call with budget check, context caching, EWMA latency & circuit breaker."""
        if tenant_id is not None:
            self.optimizer.enforce_tenant_budget(tenant_id, estimated_cost_usd=estimated_cost_usd)
        candidates = self.select_models(complexity)
        if self.budget_enforcer is not None and tenant_id is not None:
            dec = self.budget_enforcer.evaluate_budget(tenant_id, run_id, estimated_tokens, active_model=candidates[0])
            if dec.action == "halt":
                raise TenantBudgetHaltedError(dec, self.budget_enforcer.hitl_requests[-1])
            if dec.action == "downgrade":
                candidates = [dec.active_model, *[m for m in candidates if m != dec.active_model]]
        attempts, fallbacks, backoff_delays, last_reason, last_error = 0, 0, [], "unknown", None

        for idx, model_id in enumerate(candidates):
            if self.is_circuit_open(model_id):
                last_reason = "circuit_open"
                if idx + 1 < len(candidates):
                    fallbacks += 1
                    self._record_fallback(model_id, candidates[idx + 1], "circuit_open")
                continue

            cache = self.optimizer.get_or_create_context_cache(tenant_id or "default", model_id, system_prompt) if system_prompt else None
            for retry_idx in range(self.max_retries_per_model):
                attempts += 1
                t0 = self._clock()
                try:
                    raw = await invoke(model_id)
                    text = str(raw.content) if hasattr(raw, "content") else str(raw)
                    inline_err = classify_inline_error_text(text)
                    if inline_err is not None:
                        last_reason, last_error = inline_err, RuntimeError(f"Inline {inline_err} response from {model_id}")
                    else:
                        self.optimizer.record_latency(model_id, (self._clock() - t0) * 1000.0)
                        self._record_success(model_id)
                        if apply_budget and tenant_id is not None:
                            text = self.optimizer.apply_budgeted_output(tenant_id, text)
                        if tenant_id is not None and estimated_cost_usd > 0:
                            self.optimizer.record_spend(tenant_id, estimated_cost_usd)
                        return RoutedModelResult(text, model_id, attempts, fallbacks, backoff_delays, cache.cache_id if cache else None, cache.hit if cache else False)
                except Exception as exc:
                    reason = classify_retryable_exception(exc)
                    if reason is None:
                        raise
                    last_reason, last_error = reason, exc

                tripped = self._record_failure(model_id, last_reason)
                if (not tripped) and (retry_idx + 1 < self.max_retries_per_model):
                    delay = self._compute_backoff(retry_idx)
                    backoff_delays.append(delay)
                    await self._sleep(delay)
                else:
                    if idx + 1 < len(candidates):
                        fallbacks += 1
                        self._record_fallback(model_id, candidates[idx + 1], last_reason)
                    break

        raise ModelRoutingExhaustedError(f"All models exhausted ({', '.join(candidates)}); last_reason={last_reason}") from last_error
