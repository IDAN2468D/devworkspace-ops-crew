"""Per-session Agent Loop & Denial-of-Wallet (DoW) Circuit Breaker (Phase 30B)."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

from shared.events_topics import TOPIC_AGENT_DOW_ALERT, TOPIC_AGENT_LOOP_QUARANTINED
from shared.observability import InMemoryMetricsRegistry
from shared.schemas_phase30_loop_guard import (
    BurnReportSummary,
    LoopGuardDecision,
    LoopGuardStepInput,
    SessionQuarantineState,
)

METRIC_LOOP_BREAKS = "agent_loop_breaks_total"
METRIC_DOW_QUARANTINES = "agent_dow_quarantines_total"


def _fingerprint_tool_call(tool_name: str, args: dict[str, Any]) -> str:
    canonical = json.dumps({"tool": tool_name, "args": args}, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _has_ping_pong(chain: list[str]) -> bool:
    if len(chain) < 4:
        return False
    a, b, c, d = chain[-4], chain[-3], chain[-2], chain[-1]
    return a != b and a == c and b == d


class AgentLoopGuard:
    """Detects duplicate tool loops, agent ping-pong cycles, USD spikes, and cache-busting."""

    def __init__(
        self,
        *,
        max_turns: int = 12,
        max_identical_calls: int = 3,
        max_run_usd: float = 0.50,
        cron_max_run_usd: float = 0.25,
        cache_miss_streak_limit: int = 4,
        cache_hit_floor: float = 0.20,
        registry: InMemoryMetricsRegistry | None = None,
    ) -> None:
        self.max_turns = max(1, int(max_turns))
        self.max_identical_calls = max(2, int(max_identical_calls))
        self.max_run_usd = max(0.01, float(max_run_usd))
        self.cron_max_run_usd = max(0.01, float(cron_max_run_usd))
        self.cache_miss_streak_limit = max(2, int(cache_miss_streak_limit))
        self.cache_hit_floor = float(cache_hit_floor)
        self.registry = registry
        self._sessions: dict[str, SessionQuarantineState] = {}
        self._tool_counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        self.emitted_events: list[tuple[str, dict[str, Any]]] = []

    def reset(self) -> None:
        self._sessions.clear()
        self._tool_counts.clear()
        self.emitted_events.clear()

    def _cap_for_mode(self, mode: str) -> float:
        return self.cron_max_run_usd if mode == "cron" else self.max_run_usd

    def _quarantine(
        self, state: SessionQuarantineState, reason: str, *, topic: str, repeats: int = 0
    ) -> LoopGuardDecision:
        state.quarantined = True
        state.quarantine_reason = reason
        state.updated_at = datetime.now(UTC).isoformat()
        if self.registry is not None:
            self.registry.inc_counter(METRIC_LOOP_BREAKS, "Total agent loop/DoW circuit breaks.", {"tenant_id": state.tenant_id, "reason": reason})
            self.registry.inc_counter(METRIC_DOW_QUARANTINES, "Total quarantined agent runs.", {"tenant_id": state.tenant_id})
        decision = LoopGuardDecision(
            run_id=state.run_id,
            tenant_id=state.tenant_id,
            action="quarantine",
            reason=reason,
            quarantined=True,
            turn_count=state.turn_count,
            identical_tool_repeats=repeats,
            run_usd_spent=round(state.run_usd_spent, 6),
            max_run_usd=self._cap_for_mode(state.mode),
            cache_miss_streak=state.cache_miss_streak,
            event_topic=topic,
        )
        self.emitted_events.append((topic, decision.model_dump(mode="json")))
        return decision

    def evaluate_step(self, step: LoopGuardStepInput) -> LoopGuardDecision:
        """Evaluate a single agent turn, tool call, or handoff against loop & DoW thresholds."""
        state = self._sessions.get(step.run_id)
        if state is None:
            state = SessionQuarantineState(
                run_id=step.run_id, tenant_id=step.tenant_id, agent_name=step.agent_name, mode=step.mode
            )
            self._sessions[step.run_id] = state

        if state.quarantined:
            return LoopGuardDecision(
                run_id=state.run_id, tenant_id=state.tenant_id, action="quarantine",
                reason=state.quarantine_reason or "ALREADY_QUARANTINED", quarantined=True,
                turn_count=state.turn_count, run_usd_spent=round(state.run_usd_spent, 6),
                max_run_usd=self._cap_for_mode(state.mode), cache_miss_streak=state.cache_miss_streak,
            )

        state.turn_count += 1
        state.agent_name = step.agent_name
        state.run_usd_spent = round(state.run_usd_spent + float(step.step_usd), 6)
        state.updated_at = datetime.now(UTC).isoformat()

        if step.cache_hit_ratio is not None:
            state.cache_miss_streak = state.cache_miss_streak + 1 if step.cache_hit_ratio < self.cache_hit_floor else 0

        repeats = 0
        if step.tool_name:
            fp = _fingerprint_tool_call(step.tool_name, step.tool_args)
            self._tool_counts[step.run_id][fp] += 1
            repeats = self._tool_counts[step.run_id][fp]
            if repeats >= self.max_identical_calls:
                return self._quarantine(state, "DUPLICATE_TOOL_LOOP", topic=TOPIC_AGENT_LOOP_QUARANTINED, repeats=repeats)

        if step.target_agent:
            if not state.handoff_chain or state.handoff_chain[-1] != step.agent_name:
                state.handoff_chain.append(step.agent_name)
            state.handoff_chain.append(step.target_agent)
            if _has_ping_pong(state.handoff_chain):
                return self._quarantine(state, "AGENT_PING_PONG_LOOP", topic=TOPIC_AGENT_LOOP_QUARANTINED)

        if state.turn_count > self.max_turns:
            return self._quarantine(state, "MAX_TURNS_EXCEEDED", topic=TOPIC_AGENT_LOOP_QUARANTINED)

        cap = self._cap_for_mode(state.mode)
        if state.run_usd_spent >= cap:
            return self._quarantine(state, "RUN_USD_CAP_EXCEEDED", topic=TOPIC_AGENT_DOW_ALERT)

        if state.cache_miss_streak >= self.cache_miss_streak_limit:
            warn = LoopGuardDecision(
                run_id=state.run_id, tenant_id=state.tenant_id, action="warn",
                reason="PROMPT_CACHE_BUSTING", quarantined=False, turn_count=state.turn_count,
                identical_tool_repeats=repeats, run_usd_spent=state.run_usd_spent,
                max_run_usd=cap, cache_miss_streak=state.cache_miss_streak, event_topic=TOPIC_AGENT_DOW_ALERT,
            )
            self.emitted_events.append((TOPIC_AGENT_DOW_ALERT, warn.model_dump(mode="json")))
            return warn

        return LoopGuardDecision(
            run_id=state.run_id, tenant_id=state.tenant_id, action="allow", reason="OK",
            quarantined=False, turn_count=state.turn_count, identical_tool_repeats=repeats,
            run_usd_spent=state.run_usd_spent, max_run_usd=cap, cache_miss_streak=state.cache_miss_streak,
        )

    def inspect_session(self, run_id: str, *, tenant_id: str = "default") -> dict[str, Any]:
        state = self._sessions.get(run_id)
        if state is None or state.tenant_id != (tenant_id or "default"):
            return {"ok": True, "read_only": True, "found": False, "run_id": run_id, "tenant_id": tenant_id or "default"}
        return {"ok": True, "read_only": True, "found": True, "session": state.model_dump(mode="json")}

    def weekly_burn_report(self, *, tenant_id: str = "default") -> BurnReportSummary:
        tid = tenant_id or "default"
        scoped = [s for s in self._sessions.values() if s.tenant_id == tid]
        by_agent: dict[str, float] = defaultdict(float)
        for s in scoped:
            by_agent[s.agent_name] += s.run_usd_spent
        top = [{"agent": k, "usd": round(v, 6)} for k, v in sorted(by_agent.items(), key=lambda x: x[1], reverse=True)[:5]]
        return BurnReportSummary(
            tenant_id=tid,
            total_runs=len(scoped),
            quarantined_runs=sum(1 for s in scoped if s.quarantined),
            total_usd=round(sum(s.run_usd_spent for s in scoped), 6),
            top_burn_agents=top,
        )


_DEFAULT_LOOP_GUARD = AgentLoopGuard()


def get_default_loop_guard() -> AgentLoopGuard:
    """Return the process-wide default AgentLoopGuard instance."""
    return _DEFAULT_LOOP_GUARD
