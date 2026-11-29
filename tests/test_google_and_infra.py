import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from services.api_gateway import main as gateway_main
from services.auth_service import db as auth_db
from services.auth_service import main as auth_main
from services.hitl_service import handlers as hitl_handlers
from services.hitl_service import main as hitl_main
from services.ops_agent_service.agents import build_ops_supervisor
from services.ops_agent_service.mcp_connectors import CALENDAR_READ_TOOLS, MCPToolBundle
from shared.events import (
    ALL_TOPICS,
    TOPIC_DLQ,
    TOPIC_SCHEDULER_JOB_EXECUTED,
    KafkaEventBus,
)


class _DummyHTTPResponse:
    def __init__(
        self,
        status_code: int = 200,
        json_data: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.status_code = status_code
        self._json_data = json_data or {}
        self.content = json.dumps(self._json_data).encode("utf-8")
        self.headers = headers or {"content-type": "application/json"}

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise httpx.HTTPStatusError(
                f"HTTP {self.status_code}",
                request=httpx.Request("GET", "https://example.test"),
                response=httpx.Response(self.status_code),
            )

    def json(self) -> dict[str, Any]:
        return self._json_data


@pytest.fixture()
def isolated_auth_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "ms_auth.db"
    engine = create_engine(
        f"sqlite:///{db_file}", future=True, connect_args={"check_same_thread": False}
    )
    SessionLocal = sessionmaker(
        bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
    )
    auth_db.AuthBase.metadata.create_all(bind=engine)

    monkeypatch.setattr(auth_db, "engine", engine)
    monkeypatch.setattr(auth_db, "SessionLocal", SessionLocal)
    monkeypatch.setattr(auth_main, "get_auth_session", lambda: SessionLocal())
    auth_main.event_bus.published_events.clear()
    auth_main._oauth_states.clear()

    with TestClient(auth_main.app) as client:
        yield client
    engine.dispose()


def test_google_oauth_refresh_and_per_user_token_file(
    isolated_auth_client: TestClient,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    token_file = tmp_path / "google_user_token.json"
    monkeypatch.setattr(auth_main.settings, "google_client_id", "test-client-id")
    monkeypatch.setattr(auth_main.settings, "google_client_secret", "test-client-secret")
    monkeypatch.setattr(auth_main.settings, "google_user_token_path", str(token_file))

    async def fake_exchange(_code: str):
        return (
            {
                "access_token": "ya29.initial-access-token",
                "refresh_token": "1//persisted-refresh-token",
                "expires_in": 3600,
                "scope": "openid email https://www.googleapis.com/auth/calendar.events",
            },
            {
                "sub": "google-sub-refresh-1",
                "email": "refresh-user@example.com",
                "name": "Refresh User",
            },
        )

    async def fake_refresh(refresh_token: str):
        assert refresh_token == "1//persisted-refresh-token"
        return {
            "access_token": "ya29.refreshed-access-token",
            "expires_in": 7200,
        }

    monkeypatch.setattr(auth_main, "_exchange_google_code", fake_exchange)
    monkeypatch.setattr(auth_main, "_refresh_google_access_token", fake_refresh)

    login_resp = isolated_auth_client.get("/api/v1/auth/google/login")
    assert login_resp.status_code == 200
    state = login_resp.json()["state"]

    cb_resp = isolated_auth_client.get(
        "/api/v1/auth/google/callback",
        params={"code": "fake-code", "state": state},
    )
    assert cb_resp.status_code == 200
    cb_data = cb_resp.json()
    jwt_token = cb_data["access_token"]
    user_id = cb_data["user"]["user_id"]

    per_user_path = tmp_path / f"google_user_token_{user_id}.json"
    assert token_file.exists()
    assert per_user_path.exists()

    refresh_resp = isolated_auth_client.post(
        "/api/v1/auth/google/refresh",
        headers={"Authorization": f"Bearer {jwt_token}"},
    )
    assert refresh_resp.status_code == 200
    refresh_data = refresh_resp.json()
    assert refresh_data["refreshed"] is True
    assert refresh_data["google_mcp_token_saved"] is True
    assert Path(refresh_data["user_token_path"]) == per_user_path

    saved_payload = json.loads(per_user_path.read_text(encoding="utf-8"))
    assert saved_payload["access_token"] == "ya29.refreshed-access-token"
    assert saved_payload["refresh_token"] == "1//persisted-refresh-token"


def test_hitl_handlers_dry_run_mode(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(hitl_handlers.settings, "use_real_mcp", False)

    cal_res = hitl_handlers.WRITE_HANDLERS["calendar_event_create"](
        {
            "summary": "Technical Interview",
            "start_iso": "2026-12-01T10:00:00Z",
            "end_iso": "2026-12-01T10:45:00Z",
            "attendees": ["recruiter@startup.io"],
        }
    )
    assert cal_res["mode"] == "dry_run"
    assert cal_res["created_event"] is True

    gmail_res = hitl_handlers.WRITE_HANDLERS["gmail_draft"](
        {"to": "dev@example.com", "subject": "Follow-up", "body": "Hello"}
    )
    assert gmail_res["mode"] == "dry_run"
    assert gmail_res["created_draft"] is True

    drive_res = hitl_handlers.WRITE_HANDLERS["drive_move"](
        {"file_id": "file_123", "target_folder": "folder_specs"}
    )
    assert drive_res["mode"] == "dry_run"
    assert drive_res["moved"] is True


def test_hitl_handlers_live_mode_mocked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    token_file = tmp_path / "google_user_token.json"
    token_file.write_text(json.dumps({"access_token": "ya29.live-test-token"}), encoding="utf-8")

    monkeypatch.setattr(hitl_handlers.settings, "use_real_mcp", True)
    monkeypatch.setattr(hitl_handlers.settings, "google_user_token_path", str(token_file))

    calls: list[tuple[str, str]] = []

    def fake_post(url: str, **kwargs: Any) -> _DummyHTTPResponse:
        calls.append(("POST", url))
        if "calendar/v3" in url:
            return _DummyHTTPResponse(
                200, {"id": "evt_999", "htmlLink": "https://calendar.google.com/event?eid=999"}
            )
        if "gmail/v1" in url:
            return _DummyHTTPResponse(200, {"id": "draft_777"})
        raise AssertionError(f"Unexpected POST url: {url}")

    def fake_get(url: str, **kwargs: Any) -> _DummyHTTPResponse:
        calls.append(("GET", url))
        return _DummyHTTPResponse(200, {"parents": ["inbox_folder"]})

    def fake_patch(url: str, **kwargs: Any) -> _DummyHTTPResponse:
        calls.append(("PATCH", url))
        return _DummyHTTPResponse(200, {"id": "file_123", "parents": ["folder_specs"]})

    monkeypatch.setattr(hitl_handlers.httpx, "post", fake_post)
    monkeypatch.setattr(hitl_handlers.httpx, "get", fake_get)
    monkeypatch.setattr(hitl_handlers.httpx, "patch", fake_patch)

    cal_res = hitl_handlers.WRITE_HANDLERS["calendar_event_create"](
        {
            "summary": "Live Interview",
            "start_iso": "2026-12-01T10:00:00Z",
            "end_iso": "2026-12-01T10:45:00Z",
            "attendees": ["recruiter@startup.io"],
        }
    )
    assert cal_res["mode"] == "live"
    assert cal_res["event_id"] == "evt_999"

    gmail_res = hitl_handlers.WRITE_HANDLERS["gmail_draft"](
        {"to": "dev@example.com", "subject": "Live Draft", "body": "Body text"}
    )
    assert gmail_res["mode"] == "live"
    assert gmail_res["draft_id"] == "draft_777"

    drive_res = hitl_handlers.WRITE_HANDLERS["drive_move"](
        {"file_id": "file_123", "target_folder": "folder_specs"}
    )
    assert drive_res["mode"] == "live"
    assert drive_res["moved"] is True
    assert drive_res["parents"] == ["folder_specs"]
    assert len(calls) == 4


def test_google_calendar_agent_registered_and_read_only_tools():
    supervisor = build_ops_supervisor(MCPToolBundle())
    member_names = [member.name for member in supervisor.members]
    assert "GoogleCalendarAgent" in member_names

    forbidden_write_verbs = ("create", "delete", "update", "insert", "patch", "write")
    assert len(CALENDAR_READ_TOOLS) >= 3
    for tool_name in CALENDAR_READ_TOOLS:
        lower = tool_name.lower()
        assert not any(verb in lower for verb in forbidden_write_verbs), (
            f"Write tool '{tool_name}' must not be in CALENDAR_READ_TOOLS"
        )


def test_correlation_id_propagation_and_prometheus_metrics(monkeypatch: pytest.MonkeyPatch):
    with TestClient(hitl_main.app) as client:
        r1 = client.get("/health")
        assert r1.status_code == 200
        assert "x-correlation-id" in r1.headers
        assert len(r1.headers["x-correlation-id"]) == 32

        custom_cid = "corr-trace-xyz-42"
        r2 = client.get("/health", headers={"X-Correlation-ID": custom_cid})
        assert r2.status_code == 200
        assert r2.headers["x-correlation-id"] == custom_cid

        metrics_resp = client.get("/metrics")
        assert metrics_resp.status_code == 200
        assert "text/plain" in metrics_resp.headers["content-type"]
        body = metrics_resp.text
        assert "http_requests_total" in body
        assert "http_request_duration_seconds_bucket" in body
        assert 'service="hitl-service"' in body
        assert 'path="/health"' in body

    # Verify gateway propagates X-Correlation-ID to upstream requests
    captured_headers: dict[str, str] = {}

    async def fake_async_request(self, method: str, url: str, **kwargs: Any):
        captured_headers.update(kwargs.get("headers") or {})
        return _DummyHTTPResponse(200, {"ok": True})

    gateway_main.rate_limiter.reset()
    monkeypatch.setattr(gateway_main.settings, "auth_required", False)
    monkeypatch.setattr(gateway_main.settings, "rate_limit_enabled", False)
    monkeypatch.setattr(httpx.AsyncClient, "request", fake_async_request)

    with TestClient(gateway_main.app) as gw_client:
        resp = gw_client.get(
            "/api/v1/scheduler/jobs",
            headers={"X-Correlation-ID": "gw-corr-999"},
        )
        assert resp.status_code == 200
        assert resp.headers["x-correlation-id"] == "gw-corr-999"
        assert captured_headers.get("X-Correlation-ID") == "gw-corr-999"


def test_api_gateway_rate_limiting_returns_429(monkeypatch: pytest.MonkeyPatch):
    async def fake_async_request(self, method: str, url: str, **kwargs: Any):
        return _DummyHTTPResponse(200, {"items": []})

    gateway_main.rate_limiter.reset()
    monkeypatch.setattr(gateway_main.settings, "auth_required", False)
    monkeypatch.setattr(gateway_main.settings, "rate_limit_enabled", True)
    monkeypatch.setattr(gateway_main.settings, "rate_limit_requests", 2)
    monkeypatch.setattr(gateway_main.settings, "rate_limit_window_seconds", 60)
    monkeypatch.setattr(httpx.AsyncClient, "request", fake_async_request)

    with TestClient(gateway_main.app) as client:
        r1 = client.get("/api/v1/hitl/pending")
        assert r1.status_code == 200
        assert r1.headers["x-ratelimit-limit"] == "2"
        assert r1.headers["x-ratelimit-remaining"] == "1"

        r2 = client.get("/api/v1/hitl/pending")
        assert r2.status_code == 200
        assert r2.headers["x-ratelimit-remaining"] == "0"

        r3 = client.get("/api/v1/hitl/pending")
        assert r3.status_code == 429
        assert int(r3.headers["retry-after"]) >= 1
        assert r3.headers["x-ratelimit-limit"] == "2"
        assert r3.headers["x-ratelimit-remaining"] == "0"


@pytest.mark.asyncio
async def test_kafka_event_bus_retries_and_routes_to_dlq():
    assert TOPIC_SCHEDULER_JOB_EXECUTED in ALL_TOPICS

    bus = KafkaEventBus(
        service_name="test-service",
        enabled=False,
        max_retries=3,
        retry_backoff_seconds=0.0,
    )

    attempts = 0

    async def always_failing_handler(topic: str, event: Any) -> None:
        nonlocal attempts
        attempts += 1
        raise RuntimeError("transient downstream failure")

    bus.subscribe_local([TOPIC_SCHEDULER_JOB_EXECUTED], always_failing_handler)

    published = await bus.publish(
        topic=TOPIC_SCHEDULER_JOB_EXECUTED,
        event_type="scheduler.job.executed",
        payload={"job_id": "morning-brief", "status": "ok"},
    )

    assert attempts == 3
    assert len(bus.dlq_events) == 1
    dlq_event = bus.dlq_events[0]
    assert dlq_event.event_type == TOPIC_DLQ
    assert dlq_event.payload["original_topic"] == TOPIC_SCHEDULER_JOB_EXECUTED
    assert dlq_event.payload["original_event_id"] == published.event_id
    assert dlq_event.payload["attempts"] == 3
    assert "transient downstream failure" in dlq_event.payload["error"]
    assert dlq_event.payload["original_payload"] == {"job_id": "morning-brief", "status": "ok"}

    # Verify a handler that recovers before exhausting retries does not trigger DLQ
    flaky_calls = 0

    async def flaky_then_ok_handler(topic: str, event: Any) -> None:
        nonlocal flaky_calls
        flaky_calls += 1
        if flaky_calls < 2:
            raise ValueError("temporary glitch")

    bus2 = KafkaEventBus(
        service_name="test-service",
        enabled=False,
        max_retries=3,
        retry_backoff_seconds=0.0,
    )
    bus2.subscribe_local([TOPIC_SCHEDULER_JOB_EXECUTED], flaky_then_ok_handler)
    await bus2.publish(
        topic=TOPIC_SCHEDULER_JOB_EXECUTED,
        event_type="scheduler.job.executed",
        payload={"job_id": "retry-ok"},
    )
    assert flaky_calls == 2
    assert len(bus2.dlq_events) == 0


def test_executive_light_rtl_email_template_and_mime_builder():
    from services.hitl_service.email_templates import (
        build_styled_email_message,
        render_executive_email_html,
    )

    body = (
        "### סיכום יומי\n"
        "- **פגישות:** `Daily Standup` בשעה 09:30\n"
        "- קישור: https://github.com/IDAN2468D/devworkspace-ops-crew\n"
        "---\n"
        "בדיקת אבטחה: <script>alert(1)</script>"
    )
    rendered = render_executive_email_html(subject="בריף בוקר מעוצב", body=body)
    assert 'dir="rtl"' in rendered
    assert "linear-gradient(135deg,#1e3a8a 0%,#4f46e5 100%)" in rendered
    assert "עידן כזם" in rendered
    assert "DevWorkspace Ops Crew" in rendered
    assert "<strong" in rendered
    assert "<code" in rendered
    assert "<script>" not in rendered
    assert "&lt;script&gt;" in rendered

    mime_msg = build_styled_email_message("idankzm@gmail.com", "בריף בוקר מעוצב", body)
    assert mime_msg.is_multipart()
    content_types = [part.get_content_type() for part in mime_msg.walk()]
    assert "text/plain" in content_types
    assert "text/html" in content_types
