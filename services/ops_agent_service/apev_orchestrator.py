"""Phase 12 APEV Orchestrator: Analyze -> Plan -> Execute -> Verify with bounded Replan."""

from __future__ import annotations

import re
import time
from collections.abc import Awaitable, Callable
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field

from services.ops_agent_service.context_manager import ContextManager
from services.ops_agent_service.durable_runner import InMemoryDurableRunner
from services.ops_agent_service.guardrails import AgentGuardrails
from services.ops_agent_service.memory import ConversationMemoryStore
from services.ops_agent_service.model_router import classify_inline_error_text, is_rate_limit_text

_WRITE_INTENT_RE = re.compile(
    r"\b(send|delete|create|update|deploy|merge|restart|publish|schedule|שלח|מחק|צור|עדכן|פרוס)\b",
    re.IGNORECASE,
)
_UPSTREAM_ERR_RE = re.compile(r"\b(RESOURCE_EXHAUSTED|503\s+UNAVAILABLE|429\s+TOO\s+MANY\s+REQUESTS)\b", re.IGNORECASE)


class APEVPlanStep(BaseModel):
    step_id: str
    title: str
    tool_hint: str = ""
    requires_hitl: bool = False
    agent_name: str = ""
    depends_on: list[str] = Field(default_factory=list)


class APEVPhaseResult(BaseModel):
    phase: Literal["analyze", "plan", "execute", "verify", "replan"]
    status: Literal["ok", "blocked", "failed", "retry"] = "ok"
    summary: str = ""
    duration_ms: float = 0.0
    data: dict[str, Any] = Field(default_factory=dict)


class APEVVerification(BaseModel):
    passed: bool
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    feedback: str = ""
    retriable: bool = True


class APEVRunResult(BaseModel):
    workflow_id: str
    prompt: str
    final_output: str
    verified: bool
    confidence: float = 0.0
    replans_used: int = 0
    blocked: bool = False
    model_used: str = ""
    plan: list[APEVPlanStep] = Field(default_factory=list)
    phases: list[APEVPhaseResult] = Field(default_factory=list)
    executed_actions: list[dict[str, Any]] = Field(default_factory=list)


PlannerFn = Callable[[str, bool, str], Awaitable[list[APEVPlanStep]]]
ExecutorFn = Callable[[str, list[APEVPlanStep], int], Awaitable[tuple[str, str, list[dict[str, Any]]]]]
VerifierFn = Callable[[str, str, list[APEVPlanStep]], Awaitable[APEVVerification]]
PhaseHook = Callable[[APEVPhaseResult], Awaitable[None]]


async def _default_planner(_prompt: str, has_write: bool, feedback: str) -> list[APEVPlanStep]:
    suffix = f" (replan: {feedback[:80]})" if feedback else ""
    return [
        APEVPlanStep(step_id="s1", title="Gather context and inspect workspace state", tool_hint="search_hybrid_specs"),
        APEVPlanStep(step_id="s2", title=f"Execute requested operation{suffix}", tool_hint="ops_agent", requires_hitl=has_write),
        APEVPlanStep(step_id="s3", title="Verify output completeness and safety", tool_hint="guardrails_output"),
    ]


async def _default_verifier(_prompt: str, output_text: str, _plan: list[APEVPlanStep]) -> APEVVerification:
    cleaned = (output_text or "").strip()
    if not cleaned:
        return APEVVerification(passed=False, confidence=0.0, feedback="Empty agent output")
    if is_rate_limit_text(cleaned) or classify_inline_error_text(cleaned) is not None or _UPSTREAM_ERR_RE.search(cleaned):
        return APEVVerification(
            passed=False, confidence=0.1, feedback="Upstream model error or rate limit", retriable=False
        )
    if len(cleaned) < 8:
        return APEVVerification(passed=False, confidence=0.35, feedback="Output too short to satisfy request")
    return APEVVerification(passed=True, confidence=0.9, feedback="Verified output structure and safety")


def _ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 2)


class APEVOrchestrator:
    """Structured Analyze -> Plan -> Execute -> Verify loop backed by durable steps."""

    def __init__(
        self,
        *,
        guardrails: AgentGuardrails,
        context_manager: ContextManager,
        memory_store: ConversationMemoryStore,
        durable_runner: InMemoryDurableRunner | None = None,
        max_replans: int = 2,
        min_confidence: float = 0.65,
        default_planner: PlannerFn | None = None,
        default_verifier: VerifierFn | None = None,
    ) -> None:
        self._guardrails = guardrails
        self._context = context_manager
        self._memory = memory_store
        self._durable = durable_runner or InMemoryDurableRunner()
        self._max_replans = max(0, max_replans)
        self._min_confidence = min_confidence
        self._default_planner = default_planner
        self._default_verifier = default_verifier

    async def run(
        self,
        *,
        prompt: str,
        session_id: str,
        system_note: str,
        executor: ExecutorFn,
        planner: PlannerFn | None = None,
        verifier: VerifierFn | None = None,
        workflow_id: str | None = None,
        max_replans: int | None = None,
        on_phase: PhaseHook | None = None,
    ) -> APEVRunResult:
        wf_id = workflow_id or f"apev-{uuid4().hex[:12]}"
        limit = self._max_replans if max_replans is None else max(0, max_replans)
        phases: list[APEVPhaseResult] = []

        async def _emit(phase: Literal["analyze", "plan", "execute", "verify", "replan"], status: Literal["ok", "blocked", "failed", "retry"], summary: str, dur: float, data: dict[str, Any]) -> None:
            res = APEVPhaseResult(phase=phase, status=status, summary=summary, duration_ms=dur, data=data)
            phases.append(res)
            if on_phase is not None:
                await on_phase(res)

        t0 = time.perf_counter()
        in_chk = self._guardrails.check_input(prompt)
        if not in_chk.allowed:
            msg = f"Blocked by Input Guardrail ({in_chk.reason})"
            await _emit("analyze", "blocked", msg, _ms(t0), {"reason": in_chk.reason})
            return APEVRunResult(workflow_id=wf_id, prompt=prompt, final_output=msg, verified=False, blocked=True, phases=phases)

        safe_prompt = in_chk.sanitized_text or prompt
        has_write = bool(_WRITE_INTENT_RE.search(safe_prompt))
        enriched, _ = self._context.assemble(
            system_note=system_note, memory_block=self._memory.build_context_block(session_id), user_prompt=safe_prompt,
        )
        await _emit("analyze", "ok", "Input sanitized and context assembled", _ms(t0), {"has_write_intent": has_write, "masked_entities": in_chk.masked_entities})

        plan_fn = planner or self._default_planner or _default_planner
        verify_fn = verifier or self._default_verifier or _default_verifier
        plan: list[APEVPlanStep] = []
        final_output, model_used, feedback = "", "", ""
        executed_actions: list[dict[str, Any]] = []
        verified, confidence, replans_used = False, 0.0, 0

        for attempt in range(limit + 1):
            tp = time.perf_counter()
            plan = await self._durable.arun_step(wf_id, f"plan_{attempt}", plan_fn, safe_prompt, has_write, feedback)
            await _emit("plan", "ok", f"Planned {len(plan)} step(s) (attempt {attempt + 1})", _ms(tp), {"attempt": attempt + 1, "steps": [s.model_dump() for s in plan]})

            te = time.perf_counter()
            brief = "\n".join(
                f"{s.step_id}: {s.title}"
                + (f" [agent={s.agent_name}]" if s.agent_name else "")
                + (f" (after {','.join(s.depends_on)})" if s.depends_on else "")
                for s in plan
            )
            exec_prompt = f"{enriched}\n\n[APEV Plan — Attempt {attempt + 1}]\n{brief}" + (f"\n[Previous Verification Feedback]: {feedback}" if feedback else "")
            raw_out, model_used, executed_actions = await self._durable.arun_step(wf_id, f"execute_{attempt}", executor, exec_prompt, plan, attempt)
            await _emit("execute", "ok", f"Executed plan via {model_used or 'agent'}", _ms(te), {"attempt": attempt + 1, "model_used": model_used, "executed_actions": len(executed_actions)})

            tv = time.perf_counter()
            out_chk = self._guardrails.check_output(raw_out)
            final_output = out_chk.sanitized_text or raw_out
            ver = await verify_fn(safe_prompt, final_output, plan)
            confidence, verified = ver.confidence, ver.passed and ver.confidence >= self._min_confidence
            await _emit("verify", "ok" if verified else "failed", ver.feedback or ("Verified" if verified else "Verification failed"), _ms(tv), {"attempt": attempt + 1, "passed": verified, "confidence": confidence})
            if verified or not ver.retriable:
                break
            if attempt < limit:
                replans_used += 1
                feedback = ver.feedback or "Verification threshold not met"
                await _emit("replan", "retry", f"Replanning after failed verify: {feedback}", 0.0, {"attempt": attempt + 1, "feedback": feedback})

        return APEVRunResult(
            workflow_id=wf_id, prompt=safe_prompt, final_output=final_output, verified=verified,
            confidence=confidence, replans_used=replans_used, model_used=model_used,
            plan=plan, phases=phases, executed_actions=executed_actions,
        )
