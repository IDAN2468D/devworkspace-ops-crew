"""Phase 10.2 ModelRouter Optimizer: Gemini Context Cache, EWMA Latency, Daily Tenant Budget."""

from __future__ import annotations

import hashlib
import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from services.ops_agent_service.output_budget import (
    DEFAULT_OUTPUT_BUDGET_CHARS,
    apply_output_budget,
)


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    return default if raw is None else raw.strip().lower() in {"1", "true", "yes", "on"}


def _utc_day() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d")


def _norm_tenant(tenant_id: str | None) -> str:
    return (tenant_id or "").strip().lower() or "default"


class TenantBudgetExceededError(RuntimeError):
    """Raised when a tenant exceeds its daily LLM budget limit."""


@dataclass
class ContextCacheEntry:
    cache_id: str
    tenant_id: str
    model_id: str
    hit: bool
    expires_at: float
    estimated_saved_tokens: int


@dataclass
class BudgetCheckResult:
    allowed: bool
    tenant_id: str
    day_key: str
    spent_usd: float
    limit_usd: float
    remaining_usd: float
    recommended_output_chars: int


class ModelRouterOptimizer:
    """Gemini Context Caching, per-model EWMA latency routing, and daily per-tenant budget guard."""

    def __init__(
        self, *, context_cache_enabled: bool | None = None, ewma_latency_ms_limit: float | None = None,
        ewma_alpha: float = 0.3, daily_budget_usd: float | None = None, min_cache_chars: int = 256,
        clock: Callable[[], float] = time.monotonic, day_provider: Callable[[], str] = _utc_day,
    ) -> None:
        self.context_cache_enabled = _env_bool("GEMINI_CONTEXT_CACHE_ENABLED", False) if context_cache_enabled is None else bool(context_cache_enabled)
        self.ewma_latency_ms_limit = float(ewma_latency_ms_limit if ewma_latency_ms_limit is not None else os.getenv("MODEL_EWMA_LATENCY_MS_LIMIT", "8000"))
        self.ewma_alpha = min(1.0, max(0.05, float(ewma_alpha)))
        self.daily_budget_usd = float(daily_budget_usd if daily_budget_usd is not None else os.getenv("TENANT_DAILY_BUDGET_USD", "5.0"))
        self.min_cache_chars = max(1, int(min_cache_chars))
        self._clock, self._day_provider = clock, day_provider
        self._context_cache: dict[str, tuple[str, float, int]] = {}
        self._ewma_ms: dict[str, float] = {}
        self._daily_spend: dict[tuple[str, str], float] = {}

    @staticmethod
    def build_context_cache_key(tenant_id: str, model_id: str, system_prompt: str) -> str:
        tid = _norm_tenant(tenant_id)
        return f"gcache:{tid}:{model_id}:{hashlib.sha256(f'{tid}|{model_id}|{system_prompt}'.encode()).hexdigest()[:24]}"

    def get_or_create_context_cache(self, tenant_id: str, model_id: str, system_prompt: str, *, ttl_seconds: int = 1800) -> ContextCacheEntry | None:
        if not self.context_cache_enabled or len(system_prompt or "") < self.min_cache_chars:
            return None
        tid = _norm_tenant(tenant_id)
        key, now = self.build_context_cache_key(tid, model_id, system_prompt), self._clock()
        existing = self._context_cache.get(key)
        if existing is not None and existing[1] > now:
            return ContextCacheEntry(existing[0], tid, model_id, True, existing[1], existing[2])
        expires_at = now + max(1, int(ttl_seconds))
        self._context_cache[key] = (key, expires_at, max(1, len(system_prompt) // 4))
        return ContextCacheEntry(key, tid, model_id, False, expires_at, 0)

    def invalidate_context_cache(self, tenant_id: str | None = None) -> int:
        if tenant_id is None:
            count = len(self._context_cache)
            self._context_cache.clear()
            return count
        prefix = f"gcache:{_norm_tenant(tenant_id)}:"
        keys = [k for k in self._context_cache if k.startswith(prefix)]
        for k in keys:
            self._context_cache.pop(k, None)
        return len(keys)

    def record_latency(self, model_id: str, latency_ms: float) -> float:
        sample, prev = max(0.0, float(latency_ms)), self._ewma_ms.get(model_id)
        updated = sample if prev is None else (self.ewma_alpha * sample + (1.0 - self.ewma_alpha) * prev)
        self._ewma_ms[model_id] = round(updated, 2)
        return self._ewma_ms[model_id]

    def get_ewma_latency_ms(self, model_id: str) -> float | None:
        return self._ewma_ms.get(model_id)

    def is_model_slow(self, model_id: str) -> bool:
        ewma = self._ewma_ms.get(model_id)
        return ewma is not None and ewma > self.ewma_latency_ms_limit

    def prioritize_models(self, candidates: list[str]) -> list[str]:
        """Move models exceeding `ewma_latency_ms_limit` behind healthy models (slowest last)."""
        healthy = [m for m in candidates if not self.is_model_slow(m)]
        slow = sorted((m for m in candidates if self.is_model_slow(m)), key=lambda m: self._ewma_ms.get(m, float("inf")))
        return healthy + slow

    def record_spend(self, tenant_id: str, cost_usd: float) -> float:
        key = (_norm_tenant(tenant_id), self._day_provider())
        self._daily_spend[key] = round(self._daily_spend.get(key, 0.0) + max(0.0, float(cost_usd)), 6)
        return self._daily_spend[key]

    def check_tenant_budget(self, tenant_id: str, estimated_cost_usd: float = 0.0, *, limit_usd: float | None = None) -> BudgetCheckResult:
        tid, day = _norm_tenant(tenant_id), self._day_provider()
        limit = max(0.0, float(self.daily_budget_usd if limit_usd is None else limit_usd))
        spent = self._daily_spend.get((tid, day), 0.0)
        rec_chars = DEFAULT_OUTPUT_BUDGET_CHARS // 2 if (spent / limit if limit > 0 else 1.0) >= 0.8 else DEFAULT_OUTPUT_BUDGET_CHARS
        return BudgetCheckResult(
            allowed=(spent + max(0.0, float(estimated_cost_usd))) <= limit,
            tenant_id=tid, day_key=day, spent_usd=round(spent, 6), limit_usd=limit,
            remaining_usd=max(0.0, round(limit - spent, 6)), recommended_output_chars=rec_chars,
        )

    def enforce_tenant_budget(self, tenant_id: str, estimated_cost_usd: float = 0.0, *, limit_usd: float | None = None) -> BudgetCheckResult:
        res = self.check_tenant_budget(tenant_id, estimated_cost_usd, limit_usd=limit_usd)
        if not res.allowed:
            raise TenantBudgetExceededError(f"Tenant '{res.tenant_id}' exceeded daily budget ({res.spent_usd:.4f}/{res.limit_usd:.4f} USD)")
        return res

    def apply_budgeted_output(self, tenant_id: str, text: str, *, limit_usd: float | None = None) -> str:
        """Apply `output_budget.apply_output_budget` scaled by the tenant's remaining daily budget."""
        return apply_output_budget(text, max_chars=self.check_tenant_budget(tenant_id, limit_usd=limit_usd).recommended_output_chars)
