import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

import httpx

from shared.observability import InMemoryMetricsRegistry

logger = logging.getLogger(__name__)

DEFAULT_FALLBACK_MODELS: tuple[str, ...] = ("gemini-3.5-flash-lite", "gemini-2.5-flash", "gemini-2.0-flash")
LIGHT_COMPLEXITY_MODELS: tuple[str, ...] = ("gemini-3.5-flash-lite", "gemini-2.0-flash", "gemini-2.5-flash")
COMPLEX_COMPLEXITY_MODELS: tuple[str, ...] = ("gemini-2.5-pro", "gemini-2.5-flash", "gemini-3.5-flash-lite")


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


@dataclass
class _CircuitRecord:
    failure_timestamps: list[float] = field(default_factory=list)
    open_until: float = 0.0


def is_rate_limit_text(text: str) -> bool:
    """Detect Gemini 429 RESOURCE_EXHAUSTED payloads returned inline by Agno."""
    lo = text.lower()
    return "resource_exhausted" in lo or ('"code": 429' in lo and "quota" in lo) or "rate limit exceeded" in lo


def classify_retryable_exception(exc: BaseException) -> str | None:
    """Return a short reason string if exc is a 429/5xx/Timeout retryable error, else None."""
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError, httpx.TimeoutException)):
        return "timeout"
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        return "http_429" if code == 429 else (f"http_{code}" if 500 <= code < 600 else None)
    msg = str(exc).lower()
    if any(k in msg for k in ("429", "resource_exhausted", "rate limit", "quota")):
        return "http_429"
    if "timeout" in msg or "timed out" in msg:
        return "timeout"
    if any(c in msg for c in ("500", "502", "503", "504", "server error", "service unavailable")):
        return "http_5xx"
    return None


class ModelRouter:
    """Multi-model fallback router with per-model Circuit Breaker, backoff, and complexity routing."""

    def __init__(
        self,
        models: list[str] | tuple[str, ...] | None = None,
        *,
        max_retries_per_model: int = 2,
        base_backoff_seconds: float = 0.5,
        max_backoff_seconds: float = 8.0,
        failure_threshold: int = 3,
        failure_window_seconds: float = 60.0,
        cooldown_seconds: float = 120.0,
        service_name: str = "ops-agent-service",
        registry: InMemoryMetricsRegistry | None = None,
        sleep_fn: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        raw_models = list(models) if models else list(DEFAULT_FALLBACK_MODELS)
        deduped = list(dict.fromkeys(m.strip() for m in raw_models if m.strip()))
        self.models = deduped or list(DEFAULT_FALLBACK_MODELS)
        self.max_retries_per_model = max(1, int(max_retries_per_model))
        self.base_backoff_seconds = max(0.0, float(base_backoff_seconds))
        self.max_backoff_seconds = max(self.base_backoff_seconds, float(max_backoff_seconds))
        self.failure_threshold = max(1, int(failure_threshold))
        self.failure_window_seconds = max(1.0, float(failure_window_seconds))
        self.cooldown_seconds = max(1.0, float(cooldown_seconds))
        self.service_name = service_name
        self.registry = registry
        self._sleep = sleep_fn
        self._clock = clock
        self._circuits: dict[str, _CircuitRecord] = {}

    def is_circuit_open(self, model_id: str) -> bool:
        rec = self._circuits.get(model_id)
        return rec is not None and self._clock() < rec.open_until

    def _record_success(self, model_id: str) -> None:
        self._circuits[model_id] = _CircuitRecord()

    def _record_failure(self, model_id: str, reason: str) -> bool:
        now = self._clock()
        rec = self._circuits.setdefault(model_id, _CircuitRecord())
        cutoff = now - self.failure_window_seconds
        rec.failure_timestamps = [ts for ts in rec.failure_timestamps if ts >= cutoff]
        rec.failure_timestamps.append(now)
        if len(rec.failure_timestamps) >= self.failure_threshold:
            rec.open_until = now + self.cooldown_seconds
            rec.failure_timestamps.clear()
            if self.registry is not None:
                self.registry.inc_counter(
                    "agent_model_circuit_open_total",
                    "Total times a model circuit breaker opened.",
                    {"service": self.service_name, "model": model_id, "reason": reason},
                    1.0,
                )
            logger.warning("Circuit opened for model '%s' for %.0fs (%s)", model_id, self.cooldown_seconds, reason)
            return True
        return False

    def select_models(self, complexity: TaskComplexity | str | None = None) -> list[str]:
        if complexity is None:
            return list(self.models)
        resolved = TaskComplexity(str(complexity).strip().lower())
        if resolved is TaskComplexity.LIGHT:
            return list(LIGHT_COMPLEXITY_MODELS)
        if resolved is TaskComplexity.COMPLEX:
            return list(COMPLEX_COMPLEXITY_MODELS)
        return list(self.models)

    def _record_fallback(self, from_model: str, to_model: str, reason: str) -> None:
        if self.registry is not None:
            self.registry.inc_counter(
                "agent_model_fallbacks_total",
                "Total number of model fallback transitions after 429 or timeout.",
                {"service": self.service_name, "from_model": from_model, "to_model": to_model, "reason": reason},
                1.0,
            )

    def _compute_backoff(self, retry_index: int) -> float:
        return min(self.max_backoff_seconds, self.base_backoff_seconds * (2**retry_index))

    async def execute(
        self,
        invoke: Callable[[str], Awaitable[Any]],
        *,
        complexity: TaskComplexity | str | None = None,
    ) -> RoutedModelResult:
        """Execute an async model call across fallback models with circuit breaker & backoff."""
        candidates = self.select_models(complexity)
        attempts, fallbacks, backoff_delays = 0, 0, []
        last_reason, last_error = "unknown", None

        for idx, model_id in enumerate(candidates):
            if self.is_circuit_open(model_id):
                last_reason = "circuit_open"
                if idx + 1 < len(candidates):
                    fallbacks += 1
                    self._record_fallback(model_id, candidates[idx + 1], "circuit_open")
                continue

            for retry_idx in range(self.max_retries_per_model):
                attempts += 1
                try:
                    raw = await invoke(model_id)
                    text = str(raw.content) if hasattr(raw, "content") else str(raw)
                    if is_rate_limit_text(text):
                        last_reason = "http_429"
                        last_error = RuntimeError(f"Rate limit response from {model_id}")
                    else:
                        self._record_success(model_id)
                        return RoutedModelResult(text, model_id, attempts, fallbacks, backoff_delays)
                except Exception as exc:
                    reason = classify_retryable_exception(exc)
                    if reason is None:
                        raise
                    last_reason, last_error = reason, exc

                tripped = self._record_failure(model_id, last_reason)
                has_more = (not tripped) and (retry_idx + 1 < self.max_retries_per_model)
                if has_more:
                    delay = self._compute_backoff(retry_idx)
                    backoff_delays.append(delay)
                    await self._sleep(delay)
                else:
                    if idx + 1 < len(candidates):
                        fallbacks += 1
                        self._record_fallback(model_id, candidates[idx + 1], last_reason)
                    break

        raise ModelRoutingExhaustedError(
            f"All models exhausted ({', '.join(candidates)}); last_reason={last_reason}"
        ) from last_error
