import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import httpx

from shared.observability import InMemoryMetricsRegistry

logger = logging.getLogger(__name__)

DEFAULT_FALLBACK_MODELS: tuple[str, ...] = (
    "gemini-3.5-flash-lite",
    "gemini-2.5-flash",
    "gemini-2.0-flash",
)


class ModelRoutingExhaustedError(RuntimeError):
    """Raised when all configured models and retries fail with retryable errors."""


@dataclass
class RoutedModelResult:
    content: str
    model_used: str
    attempts: int
    fallbacks: int = 0
    backoff_delays: list[float] = field(default_factory=list)


def is_rate_limit_text(text: str) -> bool:
    """Detect Gemini 429 RESOURCE_EXHAUSTED payloads returned inline by Agno."""
    lowered = text.lower()
    return (
        "resource_exhausted" in lowered
        or ('"code": 429' in lowered and "quota" in lowered)
        or "rate limit exceeded" in lowered
    )


def classify_retryable_exception(exc: BaseException) -> str | None:
    """Return a short reason string if exc is a 429/Timeout retryable error, else None."""
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError, httpx.TimeoutException)):
        return "timeout"
    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        if status == 429:
            return "http_429"
        if status in (503, 504):
            return f"http_{status}"
        return None
    msg = str(exc).lower()
    if "429" in msg or "resource_exhausted" in msg or "rate limit" in msg or "quota" in msg:
        return "http_429"
    if "timeout" in msg or "timed out" in msg:
        return "timeout"
    return None


class ModelRouter:
    """Multi-model fallback router with exponential backoff on 429/Timeout."""

    def __init__(
        self,
        models: list[str] | tuple[str, ...] | None = None,
        *,
        max_retries_per_model: int = 2,
        base_backoff_seconds: float = 0.5,
        max_backoff_seconds: float = 8.0,
        service_name: str = "ops-agent-service",
        registry: InMemoryMetricsRegistry | None = None,
        sleep_fn: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        raw_models = list(models) if models else list(DEFAULT_FALLBACK_MODELS)
        deduped: list[str] = []
        for m in raw_models:
            cleaned = m.strip()
            if cleaned and cleaned not in deduped:
                deduped.append(cleaned)
        self.models = deduped or list(DEFAULT_FALLBACK_MODELS)
        self.max_retries_per_model = max(1, int(max_retries_per_model))
        self.base_backoff_seconds = max(0.0, float(base_backoff_seconds))
        self.max_backoff_seconds = max(self.base_backoff_seconds, float(max_backoff_seconds))
        self.service_name = service_name
        self.registry = registry
        self._sleep = sleep_fn

    def _record_fallback(self, from_model: str, to_model: str, reason: str) -> None:
        if self.registry is not None:
            self.registry.inc_counter(
                "agent_model_fallbacks_total",
                "Total number of model fallback transitions after 429 or timeout.",
                {
                    "service": self.service_name,
                    "from_model": from_model,
                    "to_model": to_model,
                    "reason": reason,
                },
                1.0,
            )

    def _compute_backoff(self, retry_index: int) -> float:
        return min(self.max_backoff_seconds, self.base_backoff_seconds * (2**retry_index))

    async def execute(
        self,
        invoke: Callable[[str], Awaitable[Any]],
    ) -> RoutedModelResult:
        """Execute an async model call across fallback models with exponential backoff."""
        attempts = 0
        fallbacks = 0
        backoff_delays: list[float] = []
        last_reason = "unknown"
        last_error: BaseException | None = None

        for model_idx, model_id in enumerate(self.models):
            for retry_idx in range(self.max_retries_per_model):
                attempts += 1
                try:
                    raw_result = await invoke(model_id)
                    text = (
                        str(raw_result.content)
                        if hasattr(raw_result, "content")
                        else str(raw_result)
                    )
                    if is_rate_limit_text(text):
                        last_reason = "http_429"
                        last_error = RuntimeError(f"Rate limit response from {model_id}")
                    else:
                        return RoutedModelResult(
                            content=text,
                            model_used=model_id,
                            attempts=attempts,
                            fallbacks=fallbacks,
                            backoff_delays=backoff_delays,
                        )
                except Exception as exc:
                    reason = classify_retryable_exception(exc)
                    if reason is None:
                        raise
                    last_reason = reason
                    last_error = exc

                has_more_retries = retry_idx + 1 < self.max_retries_per_model
                if has_more_retries:
                    delay = self._compute_backoff(retry_idx)
                    backoff_delays.append(delay)
                    logger.warning(
                        "Model '%s' hit %s (attempt %d/%d); backing off %.2fs",
                        model_id,
                        last_reason,
                        retry_idx + 1,
                        self.max_retries_per_model,
                        delay,
                    )
                    await self._sleep(delay)
                elif model_idx + 1 < len(self.models):
                    next_model = self.models[model_idx + 1]
                    fallbacks += 1
                    self._record_fallback(model_id, next_model, last_reason)
                    logger.warning(
                        "Falling back from model '%s' to '%s' after %s",
                        model_id,
                        next_model,
                        last_reason,
                    )

        raise ModelRoutingExhaustedError(
            f"All models exhausted ({', '.join(self.models)}); last_reason={last_reason}"
        ) from last_error
