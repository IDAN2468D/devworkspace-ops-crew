"""Phase 8.6 tests: Tomorrow.io MCP weather client (15m Redis cache), Life-Ops/Scheduler, and 5 /weather modes."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from services.mcp_server_service import tools_lifeops, weather_client
from services.notification_service.services import command_router, weather_command
from services.scheduler_service import lifeops_jobs

_MCP_URL = "https://api.tomorrow.io/v4/weather-intelligence/mcp"


class _FakeAsyncRedis:
    def __init__(self) -> None:
        self.store: dict[str, tuple[str, int | None]] = {}

    async def get(self, key: str) -> str | None:
        return self.store[key][0] if key in self.store else None

    async def set(self, key: str, value: str, ex: int | None = None) -> bool:
        self.store[key] = (value, ex)
        return True


@pytest.mark.asyncio
async def test_weather_client_json_rpc_sse_and_redis_cache():
    captured: dict[str, Any] = {"calls": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["calls"] += 1
        captured["headers"] = dict(request.headers)
        captured["body"] = json.loads(request.content.decode("utf-8"))
        if captured["calls"] == 2:
            sse = 'event: message\ndata: {"jsonrpc":"2.0","id":1,"result":{"content":[{"type":"text","text":"19C, rain 60%"}]}}\n\n'
            return httpx.Response(200, content=sse, headers={"content-type": "text/event-stream"})
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": "24C, sunny, AQI 28"}]}})

    redis = _FakeAsyncRedis()
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        first = await weather_client.fetch_tomorrow_io_summary(31.9730, 34.7925, _MCP_URL, client=client, redis_client=redis)
        second = await weather_client.fetch_tomorrow_io_summary(31.9730, 34.7925, _MCP_URL, client=client, redis_client=redis)
        sse_res = await weather_client.fetch_tomorrow_io_summary(32.08, 34.78, _MCP_URL, client=client)

    assert first is not None and first["cache_hit"] is False and "24C" in first["summary"]
    assert captured["body"]["params"]["arguments"] == {"latitude": 32.08, "longitude": 34.78, "units": "metric"}
    assert "authorization" not in {k.lower() for k in captured["headers"]}
    assert "weather:tio:31.97:34.79" in redis.store and redis.store["weather:tio:31.97:34.79"][1] == 900
    assert second is not None and second["cache_hit"] is True and second["summary"] == first["summary"]
    assert captured["calls"] == 2  # 1st live + 0 on cache hit + 1 SSE call
    assert sse_res is not None and "19C" in sse_res["summary"]


@pytest.mark.asyncio
@pytest.mark.parametrize("failure_kind", ["http_429", "http_500", "timeout", "network_error"])
async def test_weather_client_error_and_rate_limit_fallback_returns_none(failure_kind: str):
    def handler(request: httpx.Request) -> httpx.Response:
        if failure_kind == "http_429":
            return httpx.Response(429, text="Too Many Requests")
        if failure_kind == "http_500":
            return httpx.Response(500, text="Internal Server Error")
        if failure_kind == "timeout":
            raise httpx.ReadTimeout("timed out", request=request)
        raise httpx.ConnectError("network unreachable", request=request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        assert await weather_client.fetch_tomorrow_io_summary(31.9730, 34.7925, _MCP_URL, client=client) is None
    assert await weather_client.fetch_tomorrow_io_summary(31.9730, 34.7925, "") is None


@pytest.mark.asyncio
async def test_tools_lifeops_and_scheduler_live_voice_and_fallback(monkeypatch: pytest.MonkeyPatch):
    tools_lifeops.reset_mock_lifeops_store()
    monkeypatch.setenv("MCP_WEATHER_URL", _MCP_URL)
    monkeypatch.setenv("DEFAULT_WEATHER_CITY", "Rishon LeZion")
    calls = {"n": 0}

    async def fake_live(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        calls["n"] += 1
        return {"source": "tomorrow.io", "summary": "25C clear, AQI 22"}

    monkeypatch.setattr(tools_lifeops, "fetch_tomorrow_io_summary", fake_live)
    monkeypatch.setattr(weather_client, "fetch_tomorrow_io_summary", fake_live)

    assert (await tools_lifeops.morning_brief_digest(use_mock=True))["mode"] == "in_memory_fallback"
    assert calls["n"] == 0

    live_brief = await tools_lifeops.morning_brief_digest(use_mock=False)
    live_commute = await tools_lifeops.commute_weather_check(destination="Tel Aviv", use_mock=False)
    assert live_brief["mode"] == "live" and "25C clear" in live_brief["weather_summary"]
    assert live_commute["mode"] == "live" and "25C clear" in live_commute["weather_summary"]

    assert (await lifeops_jobs.run_daily_morning_brief(payload={"use_mock": True}))["mode"] == "mock"
    sched_live = await lifeops_jobs.run_daily_morning_brief(payload={"use_mock": False})
    assert sched_live["mode"] == "live"
    assert "Rishon LeZion: 25C clear, AQI 22" == sched_live["weather_summary"]
    assert "Rishon LeZion: 25C clear, AQI 22" in sched_live["voice_summary_he"]

    async def fake_none(*_args: Any, **_kwargs: Any) -> None:
        return None

    monkeypatch.setattr(tools_lifeops, "fetch_tomorrow_io_summary", fake_none)
    monkeypatch.setattr(weather_client, "fetch_tomorrow_io_summary", fake_none)
    assert (await tools_lifeops.morning_brief_digest(use_mock=False))["mode"] == "in_memory_fallback"
    assert (await lifeops_jobs.run_daily_morning_brief(payload={"use_mock": False}))["mode"] == "in_memory_fallback"


def test_weather_prompt_all_5_modes():
    p_def = weather_command.build_weather_prompt("   ")
    assert all(k in p_def for k in ("Rishon LeZion", "31.973", "34.7925", 'units="metric"', "tio_mcp_apps_show_summary", "tio_mcp_apps_show_aqi_mini"))
    p_one = weather_command.build_weather_prompt("אילת")
    assert all(k in p_one for k in ("אילת", "tio_mcp_apps_show_summary", "tio_mcp_apps_show_aqi_mini"))
    p_multi = weather_command.build_weather_prompt("תל אביב, אילת, רומא, אתונה")
    assert "tio_mcp_apps_show_current_6" in p_multi and "תל אביב, אילת, רומא, אתונה" in p_multi
    assert "c7" not in weather_command.build_weather_prompt("c1, c2, c3, c4, c5, c6, c7")
    p_aqi = weather_command.build_weather_prompt("AQI")
    assert all(k in p_aqi for k in ("Rishon LeZion", "tio_mcp_apps_show_aqi_pollutant", "tio_mcp_apps_show_aqi_pollen"))
    assert "חיפה" in weather_command.build_weather_prompt("aqi חיפה")
    p_fire = weather_command.build_weather_prompt("FIRE תל אביב, חיפה")
    assert "tio_mcp_apps_show_fire" in p_fire and "תל אביב, חיפה" in p_fire
    assert "Tel Aviv" in weather_command.build_weather_prompt("fire")


@pytest.mark.asyncio
async def test_telegram_weather_command_router_and_help(monkeypatch: pytest.MonkeyPatch):
    sent: list[tuple[str, str]] = []
    payloads: list[dict[str, Any]] = []

    async def fake_send(chat_id: str, text: str, **_kw: Any) -> dict[str, Any]:
        sent.append((chat_id, text))
        return {"ok": True}

    async def fake_api(_m: str, _p: dict[str, Any]) -> dict[str, Any]:
        return {"ok": True}

    class _FakeClient:
        def __init__(self, **_kw: Any) -> None: ...
        async def __aenter__(self) -> _FakeClient: return self
        async def __aexit__(self, *_a: Any) -> None: return None
        async def post(self, _url: str, json: dict[str, Any]) -> Any:
            payloads.append(json)
            return type("R", (), {"raise_for_status": lambda s: None, "json": lambda s: {"supervisor_output": "☀️ 24°C"}})()

    monkeypatch.setattr(weather_command, "resolve_hook", lambda n, d: fake_send if n == "_telegram_send_safe" else fake_api)
    monkeypatch.setattr(weather_command.httpx, "AsyncClient", _FakeClient)

    assert (await command_router._dispatch_slash_command("c1", "/weather", fake_send))["ok"] is True
    assert payloads[-1]["fast_mode"] is True and "Rishon LeZion" in payloads[-1]["prompt"]
    assert (await command_router._dispatch_slash_command("c1", "/weather aqi", fake_send))["ok"] is True
    assert "tio_mcp_apps_show_aqi_pollutant" in payloads[-1]["prompt"]
    assert (await command_router._dispatch_slash_command("c1", "/weather fire תל אביב, חיפה", fake_send))["ok"] is True
    assert "tio_mcp_apps_show_fire" in payloads[-1]["prompt"]
    assert (await command_router._dispatch_slash_command("c1", "/help", fake_send))["ok"] is True
    assert "/weather [עיר | aqi | fire]" in sent[-1][1]


@pytest.mark.asyncio
async def test_scheduler_live_mode_defaults_and_commute_hitl():
    from services.scheduler_service import operator_jobs

    lifeops = lifeops_jobs.build_lifeops_jobs()
    commute_job = lifeops[lifeops_jobs.COMMUTE_MEETING_CHECK_JOB_ID]
    assert commute_job.enabled is False
    assert commute_job.payload["use_mock"] is False and commute_job.payload["require_hitl"] is True
    for jid in (lifeops_jobs.LIFEOPS_MORNING_BRIEF_JOB_ID, lifeops_jobs.WEEKLY_RECEIPT_AUDIT_JOB_ID, lifeops_jobs.CRM_FOLLOWUP_SCAN_JOB_ID):
        assert lifeops[jid].payload["use_mock"] is False

    op_jobs = operator_jobs.build_operator_jobs()
    assert op_jobs["pre_meeting_dossier"].payload["use_mock"] is False
    assert op_jobs["weekly_dlq_postmortem"].payload["use_mock"] is False
    assert op_jobs["daily_cve_sweep"].payload["live"] is True
    assert op_jobs["post_deploy_canary"].payload["use_mock"] is False

    # Live mode with no real meetings -> 0 alerts (no fake Client QBR demo data)
    empty_res = await lifeops_jobs.run_commute_meeting_check(payload={"use_mock": False, "require_hitl": True, "meetings": []})
    assert empty_res["mode"] == "live" and empty_res["alerts_count"] == 0
    assert (await lifeops_jobs.run_weekly_receipt_audit(payload={"use_mock": False}))["flagged_count"] == 0
    assert (await lifeops_jobs.run_crm_followup_scan(payload={"use_mock": False}))["due_count"] == 0

    # Live mode with a real physical meeting + require_hitl=True -> enqueues HITL approval
    hitl_calls: list[dict[str, Any]] = []

    def hitl_handler(request: httpx.Request) -> httpx.Response:
        hitl_calls.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200, json={"id": "act_commute_123", "status": "pending"})

    real_meeting = [{"title": "Board Meeting", "location": "Sarona, Tel Aviv", "starts_in_minutes": 45, "eta_minutes": 20}]
    async with httpx.AsyncClient(transport=httpx.MockTransport(hitl_handler)) as client:
        hitl_res = await lifeops_jobs.run_commute_meeting_check(
            client=client,
            payload={"use_mock": False, "require_hitl": True, "meetings": real_meeting},
        )
    assert hitl_res["status"] == "pending_hitl" and hitl_res["hitl_action_id"] == "act_commute_123"
    assert len(hitl_calls) == 1 and hitl_calls[0]["action_type"] == "commute_meeting_check" and hitl_calls[0]["auto_approve"] is False
