from dataclasses import dataclass
from typing import Any

from services.ops_agent_service.context_manager import estimate_tokens
from shared.observability import InMemoryMetricsRegistry

# Approximate USD per 1M tokens (input, output)
MODEL_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "gemini-3.5-flash-lite": (0.075, 0.30),
    "gemini-3.1-flash-lite": (0.075, 0.30),
    "gemini-3.5-flash": (0.15, 0.60),
    "gemini-2.5-flash": (0.15, 0.60),
}


class CircuitBreakerTripped(RuntimeError):
    """Raised when an agent run exceeds configured step, token, or USD cost limits."""


@dataclass
class RunTelemetry:
    model_name: str
    prompt_tokens: int
    completion_tokens: int
    estimated_cost_usd: float
    steps: int
    latency_seconds: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "model_name": self.model_name,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.prompt_tokens + self.completion_tokens,
            "estimated_cost_usd": round(self.estimated_cost_usd, 6),
            "steps": self.steps,
            "latency_seconds": round(self.latency_seconds, 4),
        }


class AgentTelemetryTracker:
    """Tracks token/cost accounting, circuit-breaker limits, and Prometheus counters."""

    def __init__(
        self,
        service_name: str,
        registry: InMemoryMetricsRegistry | None = None,
        *,
        max_agent_steps: int = 12,
        max_tokens_per_run: int = 32000,
        max_cost_usd_per_run: float = 0.25,
        budget_enforcer: Any = None,
    ) -> None:
        self.service_name = service_name
        self.registry = registry
        self.max_agent_steps = max_agent_steps
        self.max_tokens_per_run = max_tokens_per_run
        self.max_cost_usd_per_run = max_cost_usd_per_run
        self.budget_enforcer = budget_enforcer
        self.total_prompt_tokens = 0
        self.total_completion_tokens = 0
        self.total_cost_usd = 0.0
        self.total_guardrail_blocks = 0

    @staticmethod
    def estimate_cost(model_name: str, prompt_tokens: int, completion_tokens: int) -> float:
        in_rate, out_rate = MODEL_PRICING_PER_1M.get(model_name, (0.10, 0.40))
        return (prompt_tokens * in_rate + completion_tokens * out_rate) / 1_000_000.0

    def check_circuit_breaker(self, *, steps: int, total_tokens: int, cost_usd: float) -> None:
        if steps > self.max_agent_steps:
            raise CircuitBreakerTripped(
                f"MAX_AGENT_STEPS exceeded ({steps} > {self.max_agent_steps})"
            )
        if total_tokens > self.max_tokens_per_run:
            raise CircuitBreakerTripped(
                f"Token ceiling exceeded ({total_tokens} > {self.max_tokens_per_run})"
            )
        if cost_usd > self.max_cost_usd_per_run:
            raise CircuitBreakerTripped(
                f"Cost ceiling exceeded (${cost_usd:.4f} > ${self.max_cost_usd_per_run:.4f})"
            )

    def record_guardrail_block(self, stage: str, reason: str) -> None:
        self.total_guardrail_blocks += 1
        if self.registry is not None:
            self.registry.inc_counter(
                "guardrail_blocks_total",
                "Total number of requests or tool calls blocked by agent guardrails.",
                {"service": self.service_name, "stage": stage, "reason": reason},
                1.0,
            )

    def record_run(
        self,
        *,
        model_name: str,
        prompt_text: str,
        output_text: str,
        latency_seconds: float,
        steps: int = 1,
        tenant_id: str | None = None,
        run_id: str = "default",
    ) -> RunTelemetry:
        prompt_tokens = estimate_tokens(prompt_text)
        completion_tokens = estimate_tokens(output_text)
        cost = self.estimate_cost(model_name, prompt_tokens, completion_tokens)
        self.check_circuit_breaker(
            steps=steps,
            total_tokens=prompt_tokens + completion_tokens,
            cost_usd=cost,
        )

        self.total_prompt_tokens += prompt_tokens
        self.total_completion_tokens += completion_tokens
        self.total_cost_usd += cost
        if self.budget_enforcer is not None and tenant_id is not None:
            self.budget_enforcer.record_usage(tenant_id, run_id, prompt_tokens + completion_tokens)

        if self.registry is not None:
            self.registry.inc_counter(
                "agent_tokens_total",
                "Total LLM tokens consumed by ops-agent-service.",
                {"service": self.service_name, "model": model_name, "type": "prompt"},
                float(prompt_tokens),
            )
            self.registry.inc_counter(
                "agent_tokens_total",
                "Total LLM tokens consumed by ops-agent-service.",
                {"service": self.service_name, "model": model_name, "type": "completion"},
                float(completion_tokens),
            )
            self.registry.inc_counter(
                "agent_cost_usd_total",
                "Estimated cumulative LLM cost in USD.",
                {"service": self.service_name, "model": model_name},
                cost,
            )

        return RunTelemetry(
            model_name=model_name,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            estimated_cost_usd=cost,
            steps=steps,
            latency_seconds=latency_seconds,
        )
