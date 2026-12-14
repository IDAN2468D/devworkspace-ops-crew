import json
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from services.api_gateway import main as gateway_main
from services.api_gateway import sse_proxy
from services.ops_agent_service import main as ops_main
from services.ops_agent_service.memory import ConversationMemoryStore
from services.ops_agent_service.model_router import ModelRouter, ModelRoutingExhaustedError
from services.ops_agent_service.semantic_cache import SemanticCache
from shared.observability import InMemoryMetricsRegistry
from shared.schemas import ActionStatus, PendingAction


def _parse_sse_frames(raw_body: str) -> list[dict[str, Any]]:
    return [json.loads(line[6:]) for line in raw_body.splitlines() if line.startswith("data: ")]


def test_semantic_cache_hit_miss_ttl_and_prometheus() -> None:
    now = [1000.0]
    registry = InMemoryMetricsRegistry()
    cache = SemanticCache(
        enabled=False,
        ttl_seconds=60,
        similarity_threshold=0.80,
        service_name="ops-agent-service",
        registry=registry,
        clock=lambda: now[0],
    )
    assert cache.get("מה יש לי ביומן היום?", namespace="s1").hit is False
    cache.set("מה יש לי ביומן היום?", "יש לך 2 פגישות היום.", namespace="s1")

    near_hit = cache.get("מה יש לי ביומן היום", namespace="s1")
    assert near_hit.hit is True
    assert near_hit.value == "יש לך 2 פגישות היום."
    assert near_hit.metadata.similarity >= 0.80

    assert cache.get("Deploy kubernetes cluster to production", namespace="s1").hit is False
    now[0] += 61.0
    assert cache.get("מה יש לי ביומן היום?", namespace="s1").hit is False

    prom = registry.render_prometheus()
    assert "semantic_cache_hits_total" in prom
    assert "semantic_cache_misses_total" in prom


@pytest.mark.asyncio
async def test_model_router_429_timeout_fallback_backoff_and_prometheus() -> None:
    registry = InMemoryMetricsRegistry()
    recorded_sleeps: list[float] = []

    async def _fake_sleep(delay: float) -> None:
        recorded_sleeps.append(delay)

    router = ModelRouter(
        models=["gemini-primary", "gemini-fallback"],
        max_retries_per_model=2,
        base_backoff_seconds=0.5,
        max_backoff_seconds=4.0,
        service_name="ops-agent-service",
        registry=registry,
        sleep_fn=_fake_sleep,
    )
    calls: list[str] = []

    async def _invoke(model_id: str) -> Any:
        calls.append(model_id)
        if model_id == "gemini-primary":
            if len(calls) == 1:
                return SimpleNamespace(content='{"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": "Quota"}}')
            raise TimeoutError("upstream model timed out")
        return SimpleNamespace(content="Fallback answer succeeded")

    res = await router.execute(_invoke)
    assert res.content == "Fallback answer succeeded"
    assert res.model_used == "gemini-fallback"
    assert res.fallbacks == 1
    assert recorded_sleeps == [0.5]
    assert calls == ["gemini-primary", "gemini-primary", "gemini-fallback"]
    assert "agent_model_fallbacks_total" in registry.render_prometheus()

    async def _always_429(_model_id: str) -> Any:
        raise RuntimeError("429 RESOURCE_EXHAUSTED")

    with pytest.raises(ModelRoutingExhaustedError):
        await router.execute(_always_429)


def test_ops_stream_endpoint_order_headers_and_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    call_count = 0

    class FakeRunner:
        async def arun(self, prompt: str) -> Any:
            nonlocal call_count
            call_count += 1
            return SimpleNamespace(content="בריף בוקר מוכן")

    sample_pending = PendingAction(
        action_id="act_1",
        agent_name="OpsSupervisor",
        action_type="gmail_send",
        summary="Send status email",
        payload={"to": "dev@example.com"},
        status=ActionStatus.PENDING,
    )

    async def _fake_pending() -> list[PendingAction]:
        return [sample_pending]

    monkeypatch.setattr(ops_main, "memory_store", ConversationMemoryStore(enabled=False))
    monkeypatch.setattr(
        ops_main,
        "semantic_cache",
        SemanticCache(enabled=False, ttl_seconds=120, registry=ops_main.metrics_registry),
    )
    monkeypatch.setattr(
        ops_main,
        "model_router",
        ModelRouter(models=["gemini-test"], max_retries_per_model=1, registry=ops_main.metrics_registry),
    )
    monkeypatch.setattr(ops_main, "build_ops_supervisor", lambda _b: FakeRunner())
    monkeypatch.setattr(ops_main, "build_fast_ops_agent", lambda _b: FakeRunner())
    monkeypatch.setattr(ops_main, "_fetch_pending_actions", _fake_pending)

    with TestClient(ops_main.app) as client:
        resp = client.post(
            "/api/v1/ops/run/stream",
            json={"prompt": "הכן בריף בוקר קצר", "session_id": "stream-s1"},
        )
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/event-stream")
        assert resp.headers.get("cache-control") == "no-cache"
        assert resp.headers.get("x-accel-buffering") == "no"

        events = _parse_sse_frames(resp.text)
        assert [e["event"] for e in events] == [
            "guardrail_check", "agent_selected", "tool_call", "hitl_enqueued", "guardrail_check", "final_answer",
        ]
        assert events[-1]["data"]["supervisor_output"] == "בריף בוקר מוכן"
        assert call_count == 1

        cached_resp = client.post(
            "/api/v1/ops/run/stream",
            json={"prompt": "הכן בריף בוקר קצר", "session_id": "stream-s1"},
        )
        cached_events = _parse_sse_frames(cached_resp.text)
        assert cached_events[-1]["event"] == "final_answer"
        assert cached_events[-1]["data"]["cache_metadata"]["cache_hit"] is True
        assert call_count == 1


def test_gateway_sse_proxy_streams_unbuffered_chunks(monkeypatch: pytest.MonkeyPatch) -> None:
    chunks = [
        b'event: agent_selected\ndata: {"event":"agent_selected","data":{"agent_name":"OpsSupervisor"}}\n\n',
        b'event: final_answer\ndata: {"event":"final_answer","data":{"supervisor_output":"ok"}}\n\n',
    ]

    class FakeStreamResponse:
        status_code = 200
        headers = {"content-type": "text/event-stream"}

        async def __aenter__(self) -> "FakeStreamResponse":
            return self

        async def __aexit__(self, *_args: Any) -> None:
            return None

        async def aiter_bytes(self):
            for chunk in chunks:
                yield chunk

    class FakeAsyncClient:
        def stream(self, **_kwargs: Any) -> FakeStreamResponse:
            return FakeStreamResponse()

        async def aclose(self) -> None:
            return None

    monkeypatch.setattr(sse_proxy, "_default_client_factory", lambda: FakeAsyncClient())

    with TestClient(gateway_main.app) as client:
        resp = client.post(
            "/api/v1/ops/run/stream",
            json={"prompt": "ping stream"},
            headers={"X-Correlation-ID": "corr-sse-123"},
        )
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/event-stream")
        assert resp.headers.get("x-accel-buffering") == "no"
        assert resp.headers.get("x-correlation-id") == "corr-sse-123"
        events = _parse_sse_frames(resp.text)
        assert [e["event"] for e in events] == ["agent_selected", "final_answer"]
        assert events[1]["data"]["supervisor_output"] == "ok"


@pytest.mark.asyncio
async def test_model_router_circuit_breaker_opens_on_429_and_recovers_after_cooldown() -> None:
    from services.ops_agent_service.model_router import TaskComplexity

    now = [1000.0]
    registry = InMemoryMetricsRegistry()

    async def _no_sleep(_delay: float) -> None:
        return None

    router = ModelRouter(
        models=["gemini-primary", "gemini-fallback"],
        max_retries_per_model=1,
        failure_threshold=3,
        failure_window_seconds=60.0,
        cooldown_seconds=120.0,
        registry=registry,
        sleep_fn=_no_sleep,
        clock=lambda: now[0],
    )
    invoked: list[str] = []

    async def _primary_429(model_id: str) -> Any:
        invoked.append(model_id)
        if model_id == "gemini-primary":
            raise RuntimeError("429 RESOURCE_EXHAUSTED")
        return SimpleNamespace(content="fallback ok")

    # 3 consecutive 429 failures within 60s trip the primary circuit breaker
    for _ in range(3):
        res = await router.execute(_primary_429)
        assert res.model_used == "gemini-fallback"
        now[0] += 5.0

    assert router.is_circuit_open("gemini-primary") is True
    assert "agent_model_circuit_open_total" in registry.render_prometheus()

    # During 120s cooldown, primary is skipped immediately without being invoked
    invoked.clear()
    res_during_cooldown = await router.execute(_primary_429)
    assert res_during_cooldown.model_used == "gemini-fallback"
    assert invoked == ["gemini-fallback"]

    # After 120s cooldown expires, primary is probed again and closes circuit on success
    now[0] += 125.0
    assert router.is_circuit_open("gemini-primary") is False

    async def _primary_recovered(model_id: str) -> Any:
        invoked.append(model_id)
        return SimpleNamespace(content=f"ok from {model_id}")

    invoked.clear()
    recovered = await router.execute(_primary_recovered)
    assert recovered.model_used == "gemini-primary"
    assert invoked == ["gemini-primary"]

    # Complexity-based routing selects lite vs advanced models
    assert router.select_models(TaskComplexity.LIGHT)[0] == "gemini-3.5-flash-lite"
    assert router.select_models(TaskComplexity.COMPLEX)[0] == "gemini-2.5-pro"


@pytest.mark.asyncio
async def test_model_router_inline_503_unavailable_triggers_fallback() -> None:
    """Inline Gemini 503 UNAVAILABLE payloads must trigger retry + fallback instead of leaking raw JSON."""
    from services.ops_agent_service.model_router import classify_inline_error_text

    inline_503 = (
        '{\n"error": {\n"code": 503,\n'
        '"message": "This model is currently experiencing high demand. Please try again later.",\n'
        '"status": "UNAVAILABLE"\n}\n}'
    )
    assert classify_inline_error_text(inline_503) == "http_503"
    assert classify_inline_error_text("הנה לינקין פארק ביוטיוב: https://youtube.com/@LinkinPark") is None

    async def _no_sleep(_d: float) -> None:
        return None

    router = ModelRouter(models=["gemini-primary", "gemini-fallback"], max_retries_per_model=1, sleep_fn=_no_sleep)
    calls: list[str] = []

    async def _invoke(model_id: str) -> Any:
        calls.append(model_id)
        if model_id == "gemini-primary":
            return SimpleNamespace(content=inline_503)
        return SimpleNamespace(content="Linkin Park YouTube channel")

    res = await router.execute(_invoke)
    assert res.content == "Linkin Park YouTube channel"
    assert res.model_used == "gemini-fallback"
    assert res.fallbacks == 1
    assert calls == ["gemini-primary", "gemini-fallback"]


@pytest.mark.asyncio
async def test_telegram_ops_task_empty_read_timeout_sends_clear_message(monkeypatch: pytest.MonkeyPatch) -> None:
    """httpx.ReadTimeout with empty str() must produce a clear Hebrew timeout notice, never a blank error."""
    import httpx

    from services.notification_service.services import commands_briefing

    sent: list[str] = []

    async def _fake_api_post(_method: str, _payload: dict[str, Any]) -> None:
        return None

    async def _fake_send(_chat_id: str, text: str, **_kwargs: Any) -> None:
        sent.append(text)

    class _TimeoutClient:
        def __init__(self, **_kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "_TimeoutClient":
            return self

        async def __aexit__(self, *_args: Any) -> None:
            return None

        async def post(self, *_args: Any, **_kwargs: Any) -> Any:
            raise httpx.ReadTimeout("")

    monkeypatch.setattr(commands_briefing, "resolve_hook", lambda _name, _fn: _fake_api_post)
    monkeypatch.setattr(commands_briefing, "_send_safe", _fake_send)
    monkeypatch.setattr(commands_briefing.httpx, "AsyncClient", _TimeoutClient)

    result = await commands_briefing._run_telegram_ops_task("chat-1", "אני רוצה את לינקין פארק ביוטיוב")
    assert result["ok"] is False
    assert result["error"] == "ReadTimeout"
    assert any("Timeout" in msg for msg in sent)
