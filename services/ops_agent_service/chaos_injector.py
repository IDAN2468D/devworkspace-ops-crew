"""Bounded Chaos Injector (disabled by default, hard-blocked in APP_ENV=prod)."""

from __future__ import annotations

import logging
import os
import time
from collections.abc import Callable
from typing import Any

from shared.schemas_phase17 import ChaosFaultConfig, ChaosFaultType

logger = logging.getLogger(__name__)
MAX_CHAOS_TTL_SECONDS = 300
PROD_ENV_NAMES = frozenset({"prod", "production"})


def _parse_bool(raw: str | None) -> bool:
    return (raw or "").strip().lower() in ("1", "true", "yes", "on")


class ChaosInjector:
    """Controlled fault injector for staging/local GameDays; strictly forbidden in prod."""

    def __init__(
        self,
        *,
        chaos_enabled: bool | None = None,
        app_env: str | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.app_env = (app_env if app_env is not None else os.getenv("APP_ENV", "local")).strip().lower()
        self.chaos_enabled = _parse_bool(os.getenv("CHAOS_ENABLED", "false")) if chaos_enabled is None else bool(chaos_enabled)
        self._clock = clock
        self._faults: dict[tuple[str, ChaosFaultType], tuple[ChaosFaultConfig, float]] = {}

    def _assert_allowed(self) -> None:
        if self.app_env in PROD_ENV_NAMES:
            raise PermissionError(f"Chaos injection is strictly forbidden in production (APP_ENV={self.app_env}).")
        if not self.chaos_enabled:
            raise PermissionError("Chaos injection is disabled (CHAOS_ENABLED=false).")

    def enable_fault(self, config: ChaosFaultConfig) -> ChaosFaultConfig:
        """Register a bounded chaos fault with TTL <= 300s after prod & flag checks."""
        self._assert_allowed()
        if config.ttl_seconds > MAX_CHAOS_TTL_SECONDS:
            raise ValueError(f"Chaos fault TTL must be <= {MAX_CHAOS_TTL_SECONDS}s (got {config.ttl_seconds}s).")
        expires_at = self._clock() + config.ttl_seconds
        key = (config.target_service.strip().lower(), config.fault_type)
        self._faults[key] = (config, expires_at)
        logger.warning("Chaos fault enabled: service=%s type=%s ttl=%ds", config.target_service, config.fault_type, config.ttl_seconds)
        return config

    def clear_fault(self, target_service: str, fault_type: ChaosFaultType | None = None) -> None:
        svc = target_service.strip().lower()
        if fault_type is not None:
            self._faults.pop((svc, fault_type), None)
            return
        for key in [k for k in self._faults if k[0] == svc]:
            self._faults.pop(key, None)

    def clear_all(self) -> None:
        self._faults.clear()

    def active_faults(self) -> list[ChaosFaultConfig]:
        now = self._clock()
        expired = [k for k, (_, exp) in self._faults.items() if now >= exp]
        for key in expired:
            self._faults.pop(key, None)
        return [cfg for cfg, _ in self._faults.values()]

    def get_fault(self, target_service: str, fault_type: ChaosFaultType) -> ChaosFaultConfig | None:
        key = (target_service.strip().lower(), fault_type)
        item = self._faults.get(key)
        if item is None:
            return None
        cfg, exp = item
        if self._clock() >= exp:
            self._faults.pop(key, None)
            return None
        return cfg

    def maybe_inject(self, target_service: str, fault_type: ChaosFaultType) -> dict[str, Any] | None:
        """Raise or emit the configured fault when active; zero-cost no-op when disabled."""
        if self.app_env in PROD_ENV_NAMES:
            raise PermissionError(f"Chaos injection is strictly forbidden in production (APP_ENV={self.app_env}).")
        if not self.chaos_enabled:
            return None
        cfg = self.get_fault(target_service, fault_type)
        if cfg is None or cfg.error_rate <= 0.0:
            return None
        if fault_type == "mcp_timeout":
            raise TimeoutError(f"[chaos] mcp_timeout on {target_service} ({cfg.latency_ms}ms)")
        if fault_type == "llm_429":
            raise RuntimeError(f"[chaos] 429 RESOURCE_EXHAUSTED on {target_service}")
        if fault_type == "redis_disconnect":
            raise ConnectionError(f"[chaos] redis_disconnect on {target_service}")
        if fault_type == "dlq_flood":
            return {"fault": "dlq_flood", "target_service": target_service, "synthetic_messages": 25}
        return None
