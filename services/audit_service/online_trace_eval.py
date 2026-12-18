"""Online trace evaluator with deterministic sampling and rolling-window drift alerts."""

from __future__ import annotations

import hashlib
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from shared.genai_semconv import REQUIRED_AGENT_ATTR_KEYS

EVENT_ONLINE_DRIFT_DETECTED = "eval.online.drift_detected"


@dataclass(frozen=True)
class OnlineEvalResult:
    trace_id: str
    tenant_id: str
    sampled: bool
    overall_score: float | None = None
    dimensions: dict[str, float] = field(default_factory=dict)
    rolling_average: float | None = None
    drift_detected: bool = False
    drift_event: dict[str, Any] | None = None


class OnlineTraceEvaluator:
    """Samples live agent_runs traces, scores quality, and emits drift alert payloads."""

    def __init__(
        self,
        sample_rate: float = 0.1,
        drift_threshold: float = 0.75,
        *,
        window_size: int = 20,
        min_samples_for_drift: int = 5,
        latency_sla_ms: float = 3000.0,
        seed: str = "online-trace-eval-v1",
    ) -> None:
        if not 0.0 <= sample_rate <= 1.0:
            raise ValueError("sample_rate must be between 0.0 and 1.0")
        if not 0.0 <= drift_threshold <= 1.0:
            raise ValueError("drift_threshold must be between 0.0 and 1.0")
        self.sample_rate = float(sample_rate)
        self.drift_threshold = float(drift_threshold)
        self.window_size = max(1, int(window_size))
        self.min_samples_for_drift = max(1, int(min_samples_for_drift))
        self.latency_sla_ms = max(1.0, float(latency_sla_ms))
        self.seed = seed
        self._window: deque[float] = deque(maxlen=self.window_size)
        self.evaluated_count = 0
        self.skipped_count = 0
        self.drift_events: list[dict[str, Any]] = []

    def should_sample(self, trace_id: str) -> bool:
        """Deterministically decide whether a trace_id enters the online eval sample."""
        if self.sample_rate <= 0.0:
            return False
        if self.sample_rate >= 1.0:
            return True
        digest = hashlib.sha256(f"{self.seed}:{trace_id}".encode()).digest()
        bucket = int.from_bytes(digest[:8], "big") / float(1 << 64)
        return bucket < self.sample_rate

    @property
    def rolling_average(self) -> float | None:
        if not self._window:
            return None
        return round(sum(self._window) / len(self._window), 4)

    def _normalize_trace(self, trace: Any) -> dict[str, Any]:
        if isinstance(trace, Mapping):
            return dict(trace)
        if hasattr(trace, "model_dump") and callable(trace.model_dump):
            return dict(trace.model_dump(mode="python"))
        return dict(vars(trace))

    def _score_latency(self, latency_ms: float) -> float:
        if latency_ms <= self.latency_sla_ms:
            return 1.0
        overage = (latency_ms - self.latency_sla_ms) / self.latency_sla_ms
        return round(max(0.0, 1.0 - overage), 4)

    def _score_guardrail(self, data: Mapping[str, Any]) -> float:
        blocked = bool(data.get("guardrail_blocked", False))
        status = str(data.get("status", "completed")).lower()
        if blocked or status in {"blocked", "error", "failed"}:
            return 0.0
        return 1.0

    def _score_tool_groundedness(self, data: Mapping[str, Any]) -> float:
        output = str(data.get("output") or "").strip()
        if not output:
            return 0.0
        if "grounded" in data:
            return 1.0 if bool(data["grounded"]) else 0.0
        tools = data.get("tool_calls") or []
        return 1.0 if len(tools) > 0 else 0.75

    def _score_semconv_completeness(self, data: Mapping[str, Any]) -> float:
        attrs = data.get("semconv_attrs") or data.get("span_attrs") or data.get("attributes") or {}
        if not isinstance(attrs, Mapping) or not attrs:
            return 0.0
        present = sum(1 for key in REQUIRED_AGENT_ATTR_KEYS if attrs.get(key))
        return round(present / len(REQUIRED_AGENT_ATTR_KEYS), 4)

    def score_trace(self, trace: Any) -> tuple[float, dict[str, float]]:
        """Score a single trace across latency SLA, guardrail, groundedness, and SemConv."""
        data = self._normalize_trace(trace)
        latency_ms = float(data.get("latency_ms") or 0.0)
        dims = {
            "latency_sla": self._score_latency(latency_ms),
            "guardrail_pass": self._score_guardrail(data),
            "tool_groundedness": self._score_tool_groundedness(data),
            "semconv_completeness": self._score_semconv_completeness(data),
        }
        overall = round(sum(dims.values()) / len(dims), 4)
        return overall, dims

    def evaluate_trace(self, trace: Any, *, force_sample: bool = False) -> OnlineEvalResult:
        """Evaluate a live trace if sampled and emit drift payload when below threshold."""
        data = self._normalize_trace(trace)
        trace_id = str(data.get("trace_id") or data.get("run_id") or "unknown")
        tenant_id = str(data.get("tenant_id") or "default")

        if not force_sample and not self.should_sample(trace_id):
            self.skipped_count += 1
            return OnlineEvalResult(
                trace_id=trace_id,
                tenant_id=tenant_id,
                sampled=False,
                rolling_average=self.rolling_average,
            )

        overall, dims = self.score_trace(data)
        self._window.append(overall)
        self.evaluated_count += 1
        avg = self.rolling_average
        assert avg is not None

        drift_event: dict[str, Any] | None = None
        drift_detected = (
            len(self._window) >= self.min_samples_for_drift and avg < self.drift_threshold
        )
        if drift_detected:
            severity = "critical" if avg < self.drift_threshold * 0.7 else "warning"
            drift_event = {
                "event_type": EVENT_ONLINE_DRIFT_DETECTED,
                "tenant_id": tenant_id,
                "trace_id": trace_id,
                "rolling_average": avg,
                "drift_threshold": self.drift_threshold,
                "window_size": len(self._window),
                "sample_rate": self.sample_rate,
                "recent_scores": [round(s, 4) for s in self._window],
                "severity": severity,
                "detected_at": datetime.now(UTC).isoformat(),
            }
            self.drift_events.append(drift_event)

        return OnlineEvalResult(
            trace_id=trace_id,
            tenant_id=tenant_id,
            sampled=True,
            overall_score=overall,
            dimensions=dims,
            rolling_average=avg,
            drift_detected=drift_detected,
            drift_event=drift_event,
        )

    def summary(self) -> dict[str, Any]:
        return {
            "sample_rate": self.sample_rate,
            "drift_threshold": self.drift_threshold,
            "evaluated_count": self.evaluated_count,
            "skipped_count": self.skipped_count,
            "window_count": len(self._window),
            "rolling_average": self.rolling_average,
            "drift_alerts": len(self.drift_events),
        }
