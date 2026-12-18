"""Shadow & Canary rollout router with read-only shadow isolation and automatic rollback."""

from __future__ import annotations

import hashlib
import inspect
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

Handler = Callable[[Any, "RouteContext"], Any]
QualityFn = Callable[[Any], float]


@dataclass(frozen=True)
class RouteContext:
    tenant_id: str
    session_id: str
    lane: str  # "primary" | "shadow" | "canary"
    side_effects_allowed: bool


@dataclass(frozen=True)
class ShadowComparisonResult:
    tenant_id: str
    session_id: str
    outputs_match: bool
    primary_latency_ms: float
    candidate_latency_ms: float
    latency_delta_ms: float
    candidate_error: str | None = None
    side_effects_allowed: bool = False


@dataclass(frozen=True)
class RouteDecision:
    mode: str
    served_by: str  # "primary" | "canary"
    response: Any
    auto_rolled_back: bool = False
    rollback_reason: str | None = None
    canary_bucket: float | None = None
    shadow_comparison: ShadowComparisonResult | None = None


async def _invoke(handler: Handler, payload: Any, ctx: RouteContext) -> Any:
    result = handler(payload, ctx)
    if inspect.isawaitable(result):
        return await result
    return result


class ShadowCanaryRouter:
    """Routes agent traffic across primary, read-only shadow, and auto-rollback canary lanes."""

    def __init__(
        self,
        *,
        mode: str = "shadow",
        canary_percent: float = 10.0,
        error_rate_threshold: float = 0.2,
        quality_threshold: float = 0.7,
        min_canary_samples: int = 5,
        quality_evaluator: QualityFn | None = None,
    ) -> None:
        if mode not in {"primary", "shadow", "canary"}:
            raise ValueError(f"Unsupported mode: {mode}")
        if not 0.0 <= canary_percent <= 100.0:
            raise ValueError("canary_percent must be between 0.0 and 100.0")
        self.mode = mode
        self.canary_percent = float(canary_percent)
        self.error_rate_threshold = float(error_rate_threshold)
        self.quality_threshold = float(quality_threshold)
        self.min_canary_samples = max(1, int(min_canary_samples))
        self.quality_evaluator = quality_evaluator

        self.auto_rolled_back = False
        self.rollback_reason: str | None = None
        self.canary_requests = 0
        self.canary_errors = 0
        self.canary_quality_scores: list[float] = []
        self.comparisons: list[ShadowComparisonResult] = []

    @staticmethod
    def canary_bucket(tenant_id: str, session_id: str) -> float:
        """Deterministic [0.0, 100.0) bucket hashed from tenant_id:session_id."""
        digest = hashlib.sha256(f"{tenant_id}:{session_id}".encode()).digest()
        return (int.from_bytes(digest[:8], "big") / float(1 << 64)) * 100.0

    def _check_rollback(self) -> None:
        if self.auto_rolled_back or self.canary_requests < self.min_canary_samples:
            return
        error_rate = self.canary_errors / self.canary_requests
        if error_rate > self.error_rate_threshold:
            self.auto_rolled_back = True
            self.rollback_reason = f"canary_error_rate {error_rate:.3f} > {self.error_rate_threshold:.3f}"
            return
        if self.canary_quality_scores:
            avg_q = sum(self.canary_quality_scores) / len(self.canary_quality_scores)
            if avg_q < self.quality_threshold:
                self.auto_rolled_back = True
                self.rollback_reason = f"canary_quality {avg_q:.3f} < {self.quality_threshold:.3f}"

    def reset_rollback(self) -> None:
        self.auto_rolled_back, self.rollback_reason = False, None
        self.canary_requests = self.canary_errors = 0
        self.canary_quality_scores.clear()

    async def route(
        self,
        *,
        tenant_id: str,
        session_id: str,
        payload: Any,
        primary_handler: Handler,
        candidate_handler: Handler | None = None,
    ) -> RouteDecision:
        primary_ctx = RouteContext(tenant_id, session_id, "primary", side_effects_allowed=True)
        if self.mode == "primary" or candidate_handler is None:
            resp = await _invoke(primary_handler, payload, primary_ctx)
            return RouteDecision(mode=self.mode, served_by="primary", response=resp)

        if self.mode == "shadow":
            t0 = time.perf_counter()
            primary_resp = await _invoke(primary_handler, payload, primary_ctx)
            primary_ms = (time.perf_counter() - t0) * 1000.0
            shadow_ctx = RouteContext(tenant_id, session_id, "shadow", side_effects_allowed=False)
            c0 = time.perf_counter()
            candidate_error, candidate_resp = None, None
            try:
                candidate_resp = await _invoke(candidate_handler, payload, shadow_ctx)
            except Exception as exc:
                candidate_error = f"{type(exc).__name__}: {exc}"
            cand_ms = (time.perf_counter() - c0) * 1000.0
            comp = ShadowComparisonResult(
                tenant_id=tenant_id, session_id=session_id,
                outputs_match=(candidate_error is None and primary_resp == candidate_resp),
                primary_latency_ms=round(primary_ms, 3), candidate_latency_ms=round(cand_ms, 3),
                latency_delta_ms=round(cand_ms - primary_ms, 3),
                candidate_error=candidate_error, side_effects_allowed=False,
            )
            self.comparisons.append(comp)
            return RouteDecision(mode="shadow", served_by="primary", response=primary_resp, shadow_comparison=comp)

        bucket = self.canary_bucket(tenant_id, session_id)
        if self.auto_rolled_back or bucket >= self.canary_percent:
            resp = await _invoke(primary_handler, payload, primary_ctx)
            return RouteDecision(
                mode="canary", served_by="primary", response=resp,
                auto_rolled_back=self.auto_rolled_back, rollback_reason=self.rollback_reason,
                canary_bucket=round(bucket, 3),
            )

        canary_ctx = RouteContext(tenant_id, session_id, "canary", side_effects_allowed=True)
        self.canary_requests += 1
        try:
            cand_resp = await _invoke(candidate_handler, payload, canary_ctx)
            if self.quality_evaluator is not None:
                self.canary_quality_scores.append(float(self.quality_evaluator(cand_resp)))
            self._check_rollback()
            return RouteDecision(
                mode="canary", served_by="canary", response=cand_resp,
                auto_rolled_back=self.auto_rolled_back, rollback_reason=self.rollback_reason,
                canary_bucket=round(bucket, 3),
            )
        except Exception:
            self.canary_errors += 1
            self._check_rollback()
            fallback_resp = await _invoke(primary_handler, payload, primary_ctx)
            return RouteDecision(
                mode="canary", served_by="primary", response=fallback_resp,
                auto_rolled_back=self.auto_rolled_back, rollback_reason=self.rollback_reason,
                canary_bucket=round(bucket, 3),
            )
