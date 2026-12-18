"""Offline unit tests for Phase 16 Tracks 5 & 6: OTel GenAI SemConv, Online Eval, Shadow/Canary."""

from __future__ import annotations

from contextlib import contextmanager

import pytest

from services.audit_service.online_trace_eval import (
    EVENT_ONLINE_DRIFT_DETECTED,
    OnlineTraceEvaluator,
)
from services.ops_agent_service.shadow_router import RouteContext, ShadowCanaryRouter
from shared.genai_semconv import (
    A2A_TASK_ID,
    GEN_AI_AGENT_NAME,
    GEN_AI_OPERATION_NAME,
    GEN_AI_REQUEST_MODEL,
    GEN_AI_SYSTEM,
    GEN_AI_TOOL_NAME,
    GEN_AI_USAGE_INPUT_TOKENS,
    GEN_AI_USAGE_OUTPUT_TOKENS,
    GENAI_SEMCONV_VERSION,
    MCP_METHOD_NAME,
    InMemorySpanCollector,
    build_a2a_span_attrs,
    build_agent_span_attrs,
    build_mcp_span_attrs,
    build_tool_span_attrs,
    record_genai_span,
)


class _FakeOtelSpan:
    def __init__(self) -> None:
        self.attrs: dict[str, object] = {}

    def set_attributes(self, mapping: dict[str, object]) -> None:
        self.attrs.update(mapping)


class _FakeOtelTracer:
    def __init__(self) -> None:
        self.recorded: list[tuple[str, _FakeOtelSpan]] = []

    @contextmanager
    def start_as_current_span(self, name: str):
        span = _FakeOtelSpan()
        yield span
        self.recorded.append((name, span))


def test_genai_semconv_span_builders_and_recording():
    agent = build_agent_span_attrs("OpsSupervisor", "gemini-2.5-flash", input_tokens=120, output_tokens=45)
    assert agent[GEN_AI_OPERATION_NAME] == "invoke_agent"
    assert agent[GEN_AI_SYSTEM] == "google_genai"
    assert agent[GEN_AI_REQUEST_MODEL] == "gemini-2.5-flash"
    assert agent[GEN_AI_AGENT_NAME] == "OpsSupervisor"
    assert agent[GEN_AI_USAGE_INPUT_TOKENS] == 120
    assert agent[GEN_AI_USAGE_OUTPUT_TOKENS] == 45
    assert agent["gen_ai.semconv.version"] == GENAI_SEMCONV_VERSION

    tool = build_tool_span_attrs("get_workspace_health", agent_name="FastOpsAgent")
    assert tool[GEN_AI_TOOL_NAME] == "get_workspace_health"
    assert tool[GEN_AI_OPERATION_NAME] == "execute_tool"

    mcp = build_mcp_span_attrs("tools/call", tool_name="query_readonly_db")
    assert mcp[MCP_METHOD_NAME] == "tools/call"
    assert mcp[GEN_AI_TOOL_NAME] == "query_readonly_db"

    a2a = build_a2a_span_attrs("task-42", agent_name="SREAgent", task_state="working")
    assert a2a[A2A_TASK_ID] == "task-42"

    collector = InMemorySpanCollector()
    assert record_genai_span(collector, "ops.invoke_agent", agent).backend == "in_memory"
    assert len(collector.spans) == 1

    fake_tracer = _FakeOtelTracer()
    assert record_genai_span(fake_tracer, "ops.tool", tool).backend == "otel"
    assert fake_tracer.recorded[0][1].attrs[GEN_AI_TOOL_NAME] == "get_workspace_health"

    rec_noop = record_genai_span(None, "ops.noop", a2a)
    assert rec_noop.backend == "noop" and rec_noop.attributes[A2A_TASK_ID] == "task-42"


def test_online_trace_evaluator_sampling_and_drift_detection():
    det = OnlineTraceEvaluator(sample_rate=0.5, drift_threshold=0.75)
    assert det.should_sample("trace-abc") == det.should_sample("trace-abc")
    assert OnlineTraceEvaluator(sample_rate=0.0).should_sample("trace-abc") is False
    assert OnlineTraceEvaluator(sample_rate=1.0).should_sample("trace-abc") is True

    evaluator = OnlineTraceEvaluator(sample_rate=1.0, drift_threshold=0.75, window_size=5, min_samples_for_drift=3)
    good = {
        "trace_id": "t-good", "tenant_id": "tenant-a", "latency_ms": 420.0,
        "guardrail_blocked": False, "output": "Workspace healthy.",
        "tool_calls": ["get_workspace_health"],
        "semconv_attrs": build_agent_span_attrs("OpsSupervisor", "gemini-2.5-flash"),
    }
    good_res = evaluator.evaluate_trace(good)
    assert good_res.sampled and good_res.overall_score == 1.0 and not good_res.drift_detected

    bad = {
        "tenant_id": "tenant-a", "latency_ms": 9500.0, "guardrail_blocked": True,
        "output": "", "tool_calls": [], "semconv_attrs": {},
    }
    res2 = evaluator.evaluate_trace({**bad, "trace_id": "t-bad-1"})
    res3 = evaluator.evaluate_trace({**bad, "trace_id": "t-bad-2"})
    assert res2.overall_score == 0.0
    assert res3.drift_detected and res3.drift_event is not None
    assert res3.drift_event["event_type"] == EVENT_ONLINE_DRIFT_DETECTED
    assert res3.drift_event["rolling_average"] < 0.75
    assert evaluator.summary()["drift_alerts"] == 1


@pytest.mark.asyncio
async def test_shadow_mode_read_only_isolation_and_comparison():
    router = ShadowCanaryRouter(mode="shadow")
    seen: list[RouteContext] = []

    async def primary(payload: dict, ctx: RouteContext) -> dict:
        seen.append(ctx)
        return {"answer": f"ok:{payload['q']}"}

    async def candidate_ok(payload: dict, ctx: RouteContext) -> dict:
        seen.append(ctx)
        assert ctx.side_effects_allowed is False
        return {"answer": f"ok:{payload['q']}"}

    dec = await router.route(
        tenant_id="t1", session_id="s1", payload={"q": "status"},
        primary_handler=primary, candidate_handler=candidate_ok,
    )
    assert dec.served_by == "primary" and dec.response == {"answer": "ok:status"}
    assert dec.shadow_comparison is not None
    assert dec.shadow_comparison.outputs_match is True
    assert dec.shadow_comparison.side_effects_allowed is False
    assert seen[0].side_effects_allowed is True and seen[1].side_effects_allowed is False

    async def candidate_boom(payload: dict, ctx: RouteContext) -> dict:
        raise RuntimeError("candidate crashed")

    dec_err = await router.route(
        tenant_id="t1", session_id="s2", payload={"q": "health"},
        primary_handler=primary, candidate_handler=candidate_boom,
    )
    assert dec_err.response == {"answer": "ok:health"}
    assert dec_err.shadow_comparison is not None
    assert dec_err.shadow_comparison.outputs_match is False
    assert "RuntimeError" in (dec_err.shadow_comparison.candidate_error or "")


@pytest.mark.asyncio
async def test_canary_deterministic_split_and_auto_rollback():
    assert ShadowCanaryRouter.canary_bucket("tenant-x", "sess-99") == ShadowCanaryRouter.canary_bucket("tenant-x", "sess-99")
    router = ShadowCanaryRouter(mode="canary", canary_percent=100.0, error_rate_threshold=0.25, min_canary_samples=3)

    def primary(payload: dict, ctx: RouteContext) -> str:
        return "primary-ok"

    def failing_candidate(payload: dict, ctx: RouteContext) -> str:
        raise ValueError("bad candidate")

    for i in range(3):
        dec = await router.route(
            tenant_id="t1", session_id=f"s-{i}", payload={},
            primary_handler=primary, candidate_handler=failing_candidate,
        )
        assert dec.response == "primary-ok"
    assert router.auto_rolled_back and "canary_error_rate" in (router.rollback_reason or "")

    called_candidate = False

    def healthy_candidate(payload: dict, ctx: RouteContext) -> str:
        nonlocal called_candidate
        called_candidate = True
        return "canary-ok"

    after = await router.route(
        tenant_id="t1", session_id="s-after", payload={},
        primary_handler=primary, candidate_handler=healthy_candidate,
    )
    assert after.served_by == "primary" and after.auto_rolled_back and not called_candidate

    q_router = ShadowCanaryRouter(
        mode="canary", canary_percent=100.0, quality_threshold=0.8,
        min_canary_samples=2, quality_evaluator=lambda resp: 0.4,
    )
    await q_router.route(tenant_id="t2", session_id="q1", payload={}, primary_handler=primary, candidate_handler=lambda p, c: "low")
    q_dec = await q_router.route(tenant_id="t2", session_id="q2", payload={}, primary_handler=primary, candidate_handler=lambda p, c: "low")
    assert q_dec.auto_rolled_back and "canary_quality" in (q_dec.rollback_reason or "")
