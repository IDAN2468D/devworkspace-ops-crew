import asyncio
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from services.notification_service import channels as notif_channels
from services.notification_service import main as notif_main
from services.notification_service.config import NotificationSettings
from shared.events import (
    TOPIC_HITL_ACTION_REQUESTED,
    TOPIC_OPS_RUN_COMPLETED,
    TOPIC_SCHEDULER_JOB_EXECUTED,
)


class _MockResponse:
    def __init__(self, json_data: dict[str, Any], status_code: int = 200) -> None:
        self._json_data = json_data
        self.status_code = status_code
        self.text = str(json_data)

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise httpx.HTTPStatusError(
                f"HTTP {self.status_code}",
                request=httpx.Request("POST", "http://mock"),
                response=httpx.Response(self.status_code),
            )

    def json(self) -> dict[str, Any]:
        return self._json_data


@pytest.fixture()
def isolated_notification_client():
    notif_main.dispatcher.clear_history()
    notif_main.event_bus.published_events.clear()
    notif_main.event_bus._local_subscribers.clear()
    # Ensure default dry-run settings
    notif_main.settings.telegram_bot_token = ""
    notif_main.settings.telegram_chat_id = ""
    notif_main.settings.telegram_webhook_secret = ""
    notif_main.settings.slack_webhook_url = ""
    notif_main.settings.slack_signing_secret = ""
    with TestClient(notif_main.app) as client:
        yield client


def test_health_and_metrics(isolated_notification_client: TestClient):
    resp = isolated_notification_client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["service"] == "notification-service"
    assert body["status"] == "ok"
    assert body["telegram_configured"] is False
    assert body["slack_configured"] is False

    metrics_resp = isolated_notification_client.get("/metrics")
    assert metrics_resp.status_code == 200
    assert "http_requests_total" in metrics_resp.text


def test_kafka_hitl_action_requested_renders_buttons_in_dry_run(
    isolated_notification_client: TestClient,
):
    asyncio.run(
        notif_main.event_bus.publish(
            topic=TOPIC_HITL_ACTION_REQUESTED,
            event_type="hitl.action.requested",
            key="act_1234",
            payload={
                "action_id": "act_1234",
                "agent_name": "GitHubAgent",
                "action_type": "github_create_issue",
                "summary": "Open issue for flaky CI job",
            },
        )
    )

    hist_resp = isolated_notification_client.get("/api/v1/notifications/history")
    assert hist_resp.status_code == 200
    data = hist_resp.json()
    assert data["total"] == 2

    by_channel = {item["channel"]: item for item in data["notifications"]}
    assert set(by_channel.keys()) == {"telegram", "slack"}

    tg = by_channel["telegram"]
    assert tg["mode"] == "dry_run"
    assert tg["delivered"] is True
    assert tg["action_id"] == "act_1234"
    keyboard = tg["payload"]["reply_markup"]["inline_keyboard"][0]
    assert keyboard[0]["callback_data"] == "approve:act_1234"
    assert keyboard[1]["callback_data"] == "reject:act_1234"

    sl = by_channel["slack"]
    assert sl["mode"] == "dry_run"
    assert sl["delivered"] is True
    action_blocks = [b for b in sl["payload"]["blocks"] if b["type"] == "actions"]
    assert len(action_blocks) == 1
    values = [el["value"] for el in action_blocks[0]["elements"]]
    assert values == ["approve:act_1234", "reject:act_1234"]


def test_kafka_ops_run_and_scheduler_events_dispatch_summaries(
    isolated_notification_client: TestClient,
):
    asyncio.run(
        notif_main.event_bus.publish(
            topic=TOPIC_OPS_RUN_COMPLETED,
            event_type="ops.run.completed",
            payload={
                "summary": "Morning brief generated with 2 pending actions",
                "pending_actions_count": 2,
            },
        )
    )
    asyncio.run(
        notif_main.event_bus.publish(
            topic=TOPIC_SCHEDULER_JOB_EXECUTED,
            event_type="scheduler.job.executed",
            key="morning_brief",
            payload={
                "job_id": "morning_brief",
                "name": "Daily Morning Brief",
                "job_type": "morning_brief",
                "status": "succeeded",
            },
        )
    )

    resp = isolated_notification_client.get(
        "/api/v1/notifications/history",
        params={"channel": "telegram"},
    )
    assert resp.status_code == 200
    items = resp.json()["notifications"]
    assert len(items) == 2
    event_types = {item["event_type"] for item in items}
    assert event_types == {"ops.run.completed", "scheduler.job.executed"}
    # Non-HITL events should not attach inline_keyboard buttons
    for item in items:
        assert "reply_markup" not in item["payload"]


def test_custom_notification_endpoint_and_history_filter(
    isolated_notification_client: TestClient,
):
    resp = isolated_notification_client.post(
        "/api/v1/notifications/test",
        json={
            "message": "Deployment finished successfully",
            "title": "CI Alert",
            "channels": ["slack"],
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["dispatched"] == 1
    assert body["records"][0]["channel"] == "slack"
    assert body["records"][0]["mode"] == "dry_run"

    bad = isolated_notification_client.post(
        "/api/v1/notifications/test",
        json={"message": "Hi", "channels": ["sms"]},
    )
    assert bad.status_code == 400


def test_live_dispatch_posts_to_telegram_and_slack(monkeypatch: pytest.MonkeyPatch):
    posted: list[tuple[str, dict[str, Any]]] = []

    class FakeAsyncClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "FakeAsyncClient":
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def post(self, url: str, json: dict[str, Any]) -> _MockResponse:
            posted.append((url, json))
            return _MockResponse({"ok": True})

    monkeypatch.setattr(notif_channels.httpx, "AsyncClient", FakeAsyncClient)

    live_settings = NotificationSettings(
        telegram_bot_token="12345:TEST_TOKEN",
        telegram_chat_id="-100999",
        slack_webhook_url="https://hooks.slack.com/services/T00/B00/XXX",
    )
    dispatcher = notif_channels.NotificationDispatcher(live_settings)
    records = asyncio.run(
        dispatcher.dispatch(
            text="Approve PR #42?",
            event_type="hitl.action.requested",
            action_id="pr42",
            title="PR Review",
        )
    )
    assert len(records) == 2
    assert all(r.mode == "live" and r.delivered for r in records)
    assert posted[0][0] == "https://api.telegram.org/bot12345:TEST_TOKEN/sendMessage"
    assert posted[0][1]["chat_id"] == "-100999"
    assert posted[1][0] == "https://hooks.slack.com/services/T00/B00/XXX"


def test_telegram_callback_forwards_approval_and_verifies_secret(
    isolated_notification_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
):
    captured: list[tuple[str, dict[str, Any]]] = []

    class FakeAsyncClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "FakeAsyncClient":
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def post(self, url: str, json: dict[str, Any]) -> _MockResponse:
            captured.append((url, json))
            return _MockResponse({"action_id": "act_77", "status": "executed"})

    monkeypatch.setattr(notif_main.httpx, "AsyncClient", FakeAsyncClient)
    monkeypatch.setattr(notif_main.settings, "telegram_webhook_secret", "super-secret-token")

    # Missing secret -> 403
    unauth = isolated_notification_client.post(
        "/api/v1/notifications/telegram/callback",
        json={"callback_query": {"id": "cb1", "data": "approve:act_77"}},
    )
    assert unauth.status_code == 403

    # Valid secret + approve -> forwards to HITL /decide
    ok_resp = isolated_notification_client.post(
        "/api/v1/notifications/telegram/callback",
        headers={"X-Telegram-Bot-Api-Secret-Token": "super-secret-token"},
        json={"callback_query": {"id": "cb2", "data": "approve:act_77"}},
    )
    assert ok_resp.status_code == 200
    body = ok_resp.json()
    assert body["ok"] is True
    assert body["action_id"] == "act_77"
    assert body["approved"] is True
    assert captured[-1][0].endswith("/api/v1/hitl/act_77/decide")
    assert captured[-1][1] == {"approve": True, "note": "Decided via Telegram"}

    # Valid secret + reject -> forwards approve=False
    rej_resp = isolated_notification_client.post(
        "/api/v1/notifications/telegram/callback",
        headers={"X-Telegram-Bot-Api-Secret-Token": "super-secret-token"},
        json={"callback_query": {"id": "cb3", "data": "reject:act_77"}},
    )
    assert rej_resp.status_code == 200
    assert captured[-1][1] == {"approve": False, "note": "Decided via Telegram"}

    # Invalid callback_data -> 400
    bad_resp = isolated_notification_client.post(
        "/api/v1/notifications/telegram/callback",
        headers={"X-Telegram-Bot-Api-Secret-Token": "super-secret-token"},
        json={"callback_query": {"id": "cb4", "data": "invalid_format"}},
    )
    assert bad_resp.status_code == 400


def test_slack_interactive_forwards_to_hitl(
    isolated_notification_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
):
    captured: list[tuple[str, dict[str, Any]]] = []

    class FakeAsyncClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "FakeAsyncClient":
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def post(self, url: str, json: dict[str, Any]) -> _MockResponse:
            captured.append((url, json))
            if "missing_id" in url:
                return _MockResponse({"detail": "Action 'missing_id' not found"}, status_code=404)
            return _MockResponse({"action_id": "act_88", "status": "executed"})

    monkeypatch.setattr(notif_main.httpx, "AsyncClient", FakeAsyncClient)

    # Direct JSON with approve bool
    resp1 = isolated_notification_client.post(
        "/api/v1/notifications/slack/interactive",
        json={"action_id": "act_88", "approve": True},
    )
    assert resp1.status_code == 200
    assert resp1.json()["approved"] is True
    assert captured[-1][0].endswith("/api/v1/hitl/act_88/decide")
    assert captured[-1][1] == {"approve": True, "note": "Decided via Slack"}

    # Direct JSON with decision string
    resp2 = isolated_notification_client.post(
        "/api/v1/notifications/slack/interactive",
        json={"action_id": "act_88", "decision": "reject", "note": "Not now"},
    )
    assert resp2.status_code == 200
    assert resp2.json()["approved"] is False
    assert captured[-1][1] == {"approve": False, "note": "Not now"}

    # Slack Block Kit interactive payload format
    resp3 = isolated_notification_client.post(
        "/api/v1/notifications/slack/interactive",
        json={"actions": [{"action_id": "hitl_approve", "value": "approve:act_99"}]},
    )
    assert resp3.status_code == 200
    assert resp3.json()["action_id"] == "act_99"
    assert captured[-1][0].endswith("/api/v1/hitl/act_99/decide")

    # Upstream 404 propagation
    resp4 = isolated_notification_client.post(
        "/api/v1/notifications/slack/interactive",
        json={"action_id": "missing_id", "approve": True},
    )
    assert resp4.status_code == 404

    # Invalid payload -> 400
    resp5 = isolated_notification_client.post(
        "/api/v1/notifications/slack/interactive",
        json={},
    )
    assert resp5.status_code == 400


def test_telegram_polling_callback_query_processor(monkeypatch: pytest.MonkeyPatch):
    calls: list[tuple[str, dict[str, Any]]] = []

    class FakeAsyncClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "FakeAsyncClient":
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def post(self, url: str, json: dict[str, Any]) -> _MockResponse:
            calls.append((url, json))
            if "already_done" in url:
                return _MockResponse(
                    {"detail": "Action 'already_done' is already 'executed'"},
                    status_code=409,
                )
            return _MockResponse({"ok": True, "status": "executed"})

    monkeypatch.setattr(notif_main.httpx, "AsyncClient", FakeAsyncClient)
    monkeypatch.setattr(notif_main.settings, "telegram_bot_token", "999:POLL_TOKEN")
    monkeypatch.setattr(notif_main.settings, "telegram_chat_id", "123456")

    # 1) Approve flow
    res_approve = asyncio.run(
        notif_main._process_telegram_callback_query(
            {
                "id": "cb_approve_1",
                "data": "approve:act_501",
                "message": {"chat": {"id": 777888}},
            }
        )
    )
    assert res_approve["ok"] is True
    assert res_approve["approved"] is True
    assert calls[0][0].endswith("/api/v1/hitl/act_501/decide")
    assert calls[0][1] == {"approve": True, "note": "Decided via Telegram"}
    assert calls[1][0] == "https://api.telegram.org/bot999:POLL_TOKEN/answerCallbackQuery"
    assert calls[1][1]["callback_query_id"] == "cb_approve_1"
    assert "approved and executed" in calls[1][1]["text"]
    assert calls[2][0] == "https://api.telegram.org/bot999:POLL_TOKEN/sendMessage"
    assert calls[2][1]["chat_id"] == "777888"
    assert calls[2][1]["text"] == "✅ Action act_501 approved and executed"

    # 2) Reject flow
    calls.clear()
    res_reject = asyncio.run(
        notif_main._process_telegram_callback_query(
            {
                "id": "cb_reject_2",
                "data": "reject:act_502",
                "message": {"chat": {"id": 777888}},
            }
        )
    )
    assert res_reject["ok"] is True
    assert res_reject["approved"] is False
    assert calls[0][0].endswith("/api/v1/hitl/act_502/decide")
    assert calls[0][1] == {"approve": False, "note": "Decided via Telegram"}
    assert calls[1][0].endswith("/answerCallbackQuery")
    assert calls[2][1]["text"] == "❌ Action act_502 rejected"

    # 3) Already-decided / error flow (409) still answers callback and informs user
    calls.clear()
    res_err = asyncio.run(
        notif_main._process_telegram_callback_query(
            {
                "id": "cb_err_3",
                "data": "approve:already_done",
                "message": {"chat": {"id": 777888}},
            }
        )
    )
    assert res_err["ok"] is False
    assert "already" in res_err["error"]
    assert calls[1][0].endswith("/answerCallbackQuery")
    assert "already" in calls[2][1]["text"]


def test_parse_telegram_schedule_args_formats():
    daily = notif_main.parse_telegram_schedule_args("08:30 הכן לי בריף בוקר מהמיילים")
    assert daily == {
        "cron_expression": "30 8 * * *",
        "interval_minutes": 1440,
        "prompt": "הכן לי בריף בוקר מהמיילים",
    }

    mins = notif_main.parse_telegram_schedule_args("45m בדוק מיילים דחופים")
    assert mins == {
        "cron_expression": None,
        "interval_minutes": 45,
        "prompt": "בדוק מיילים דחופים",
    }

    hours = notif_main.parse_telegram_schedule_args("2h סקור PRs פתוחים")
    assert hours == {
        "cron_expression": None,
        "interval_minutes": 120,
        "prompt": "סקור PRs פתוחים",
    }

    cron = notif_main.parse_telegram_schedule_args("0 9 * * 0-4 בריף בוקר לימי עבודה")
    assert cron == {
        "cron_expression": "0 9 * * 0-4",
        "interval_minutes": 60,
        "prompt": "בריף בוקר לימי עבודה",
    }

    with pytest.raises(ValueError):
        notif_main.parse_telegram_schedule_args("")
    with pytest.raises(ValueError):
        notif_main.parse_telegram_schedule_args("25:99 שעה שגויה")


def test_telegram_free_text_task_auto_executes_and_rejects_unauthorized_chat(
    isolated_notification_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
):
    calls: list[tuple[str, str, dict[str, Any] | None]] = []

    class FakeAsyncClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "FakeAsyncClient":
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def post(self, url: str, json: dict[str, Any] | None = None) -> _MockResponse:
            calls.append(("POST", url, json))
            if url.endswith("/api/v1/ops/run"):
                return _MockResponse(
                    {
                        "supervisor_output": "קבעתי עבורך פגישת סנכרון מחר ב-10:00.",
                        "pending_actions": [],
                        "executed_actions": [
                            {
                                "action_id": "act_auto1",
                                "agent_name": "GoogleCalendarAgent",
                                "action_type": "calendar_event_create",
                                "summary": "קביעת אירוע ביומן 'סנכרון צוות'",
                                "payload": {"summary": "סנכרון צוות"},
                                "status": "executed",
                                "execution_result": {
                                    "mode": "live",
                                    "created_event": True,
                                    "html_link": "https://calendar.google.com/event?eid=123",
                                },
                            }
                        ],
                    }
                )
            return _MockResponse({"ok": True})

    monkeypatch.setattr(notif_main.httpx, "AsyncClient", FakeAsyncClient)
    monkeypatch.setattr(notif_main.settings, "telegram_bot_token", "999:TASK_TOKEN")
    monkeypatch.setattr(notif_main.settings, "telegram_chat_id", "123456")
    monkeypatch.setattr(notif_main.settings, "telegram_auto_execute", True)

    # 1) Unauthorized chat is blocked before calling ops-agent-service
    unauth_resp = isolated_notification_client.post(
        "/api/v1/notifications/telegram/callback",
        json={"message": {"chat": {"id": 999999}, "text": "תקבע לי פגישה"}},
    )
    assert unauth_resp.status_code == 200
    assert unauth_resp.json()["authorized"] is False
    assert not any(url.endswith("/api/v1/ops/run") for _, url, _ in calls)

    # 2) Authorized chat runs OpsSupervisor with auto_approve=True and sends full reply
    calls.clear()
    ok_resp = isolated_notification_client.post(
        "/api/v1/notifications/telegram/callback",
        json={"message": {"chat": {"id": 123456}, "text": "תקבע לי פגישת סנכרון מחר ב-10:00"}},
    )
    assert ok_resp.status_code == 200
    body = ok_resp.json()
    assert body["ok"] is True
    assert body["type"] == "task"
    assert body["auto_approve"] is True
    assert body["executed_actions_count"] == 1

    ops_calls = [payload for _, url, payload in calls if url.endswith("/api/v1/ops/run")]
    assert len(ops_calls) == 1
    assert ops_calls[0] == {
        "prompt": "תקבע לי פגישת סנכרון מחר ב-10:00",
        "session_id": "telegram:123456",
        "auto_approve": True,
        "source": "telegram",
    }

    tg_messages = [
        payload["text"]
        for _, url, payload in calls
        if url.endswith("/sendMessage") and isinstance(payload, dict)
    ]
    assert any("קבעתי עבורך פגישת סנכרון" in m for m in tg_messages)
    assert any("calendar_event_create" in m and "act_auto1" in m for m in tg_messages)


def test_telegram_schedule_jobs_trigger_and_delete_commands(monkeypatch: pytest.MonkeyPatch):
    calls: list[tuple[str, str, dict[str, Any] | None]] = []

    class FakeAsyncClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "FakeAsyncClient":
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def post(self, url: str, json: dict[str, Any] | None = None) -> _MockResponse:
            calls.append(("POST", url, json))
            if url.endswith("/api/v1/scheduler/jobs"):
                assert json is not None
                return _MockResponse(json)
            if url.endswith("/trigger"):
                return _MockResponse(
                    {
                        "job_id": "tg_abcd1234",
                        "last_status": "succeeded",
                        "last_result": {"supervisor_output": "בריף בוקר בוצע בהצלחה"},
                    }
                )
            return _MockResponse({"ok": True})

        async def get(self, url: str) -> _MockResponse:
            calls.append(("GET", url, None))
            return _MockResponse(
                [  # type: ignore[arg-type]
                    {
                        "job_id": "tg_abcd1234",
                        "name": "הכן בריף בוקר",
                        "cron_expression": "30 8 * * *",
                        "interval_minutes": 1440,
                        "last_status": "succeeded",
                    }
                ]
            )

        async def delete(self, url: str) -> _MockResponse:
            calls.append(("DELETE", url, None))
            return _MockResponse({"deleted": True, "job_id": "tg_abcd1234"})

    monkeypatch.setattr(notif_main.httpx, "AsyncClient", FakeAsyncClient)
    monkeypatch.setattr(notif_main.settings, "telegram_bot_token", "999:SCHED_TOKEN")
    monkeypatch.setattr(notif_main.settings, "telegram_chat_id", "123456")
    monkeypatch.setattr(notif_main.settings, "telegram_auto_execute", True)

    # /schedule
    sched_res = asyncio.run(
        notif_main._process_telegram_message(
            {"chat": {"id": 123456}, "text": "/schedule 08:30 הכן בריף בוקר"}
        )
    )
    assert sched_res["ok"] is True
    assert sched_res["type"] == "schedule"
    created_job_calls = [p for m, u, p in calls if m == "POST" and u.endswith("/api/v1/scheduler/jobs")]
    assert len(created_job_calls) == 1
    assert created_job_calls[0]["cron_expression"] == "30 8 * * *"
    assert created_job_calls[0]["payload"]["auto_approve"] is True

    # /jobs
    jobs_res = asyncio.run(
        notif_main._process_telegram_message({"chat": {"id": 123456}, "text": "/jobs"})
    )
    assert jobs_res["ok"] is True
    assert jobs_res["count"] == 1

    # /trigger
    trig_res = asyncio.run(
        notif_main._process_telegram_message(
            {"chat": {"id": 123456}, "text": "/trigger tg_abcd1234"}
        )
    )
    assert trig_res["ok"] is True
    assert trig_res["status"] == "succeeded"

    # /deletejob
    del_res = asyncio.run(
        notif_main._process_telegram_message(
            {"chat": {"id": 123456}, "text": "/deletejob tg_abcd1234"}
        )
    )
    assert del_res["ok"] is True


def test_hitl_auto_approve_executes_immediately_without_pending_alert(
    tmp_path: Any,
    monkeypatch: pytest.MonkeyPatch,
):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from services.hitl_service import db as hitl_db
    from services.hitl_service import main as hitl_main
    from services.ops_agent_service import tools as ops_tools
    from shared.events import TOPIC_HITL_ACTION_DECIDED, TOPIC_HITL_ACTION_REQUESTED

    db_file = tmp_path / "hitl_auto.db"
    engine = create_engine(
        f"sqlite:///{db_file}",
        future=True,
        connect_args={"check_same_thread": False},
    )
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    hitl_db.HITLBase.metadata.create_all(bind=engine)
    monkeypatch.setattr(hitl_db, "engine", engine)
    monkeypatch.setattr(hitl_db, "SessionLocal", SessionLocal)
    monkeypatch.setattr(hitl_main, "get_hitl_session", lambda: SessionLocal())
    hitl_main.event_bus.published_events.clear()
    hitl_main.event_bus._local_subscribers.clear()

    with TestClient(hitl_main.app) as hitl_client:
        def fake_post(url: str, json: dict[str, Any], timeout: float):
            resp = hitl_client.post("/api/v1/hitl/enqueue", json=json)
            return httpx.Response(resp.status_code, json=resp.json(), request=httpx.Request("POST", url))

        monkeypatch.setattr(ops_tools.httpx, "post", fake_post)

        with ops_tools.hitl_execution_scope(auto_approve=True, decision_note="Auto-executed via telegram") as executed:
            tool_msg = ops_tools.request_gmail_draft(
                to="dev@company.io",
                subject="סיכום משימה",
                body="בוצע אוטומטית מהטלגרם",
            )

        assert "Auto-executed immediately" in tool_msg
        assert len(executed) == 1
        assert executed[0]["status"] == "executed"
        assert executed[0]["decision_note"] == "Auto-executed via telegram"
        assert hitl_client.get("/api/v1/hitl/pending").json() == []

        topics = [evt_topic for evt_topic, _ in hitl_main.event_bus.published_events]
        assert TOPIC_HITL_ACTION_DECIDED in topics
        assert TOPIC_HITL_ACTION_REQUESTED not in topics

    engine.dispose()


def test_hitl_high_risk_gmail_send_falls_back_to_pending_under_auto_approve(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from services.hitl_service import db as hitl_db
    from services.hitl_service import main as hitl_main
    from services.ops_agent_service import tools as ops_tools

    db_file = tmp_path / "hitl_high_risk_fallback.db"
    engine = create_engine(
        f"sqlite:///{db_file}",
        future=True,
        connect_args={"check_same_thread": False},
    )
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    hitl_db.HITLBase.metadata.create_all(bind=engine)
    monkeypatch.setattr(hitl_db, "engine", engine)
    monkeypatch.setattr(hitl_db, "SessionLocal", SessionLocal)
    monkeypatch.setattr(hitl_main, "get_hitl_session", lambda: SessionLocal())
    hitl_main.event_bus.published_events.clear()
    hitl_main.event_bus._local_subscribers.clear()

    with TestClient(hitl_main.app) as hitl_client:
        def fake_post(url: str, json: dict[str, Any], timeout: float):
            resp = hitl_client.post("/api/v1/hitl/enqueue", json=json)
            return httpx.Response(resp.status_code, json=resp.json(), request=httpx.Request("POST", url))

        monkeypatch.setattr(ops_tools.httpx, "post", fake_post)

        with ops_tools.hitl_execution_scope(auto_approve=True, decision_note="Auto-executed via telegram") as executed:
            tool_msg = ops_tools.request_gmail_send(
                to="user@company.io",
                subject="עדכון חשוב",
                body="תוכן המייל",
            )

        assert "blocked by policy" in tool_msg
        assert "queued for HITL approval" in tool_msg
        assert executed == []
        pending = hitl_client.get("/api/v1/hitl/pending").json()
        assert len(pending) == 1
        assert pending[0]["action_type"] == "gmail_send"
        assert pending[0]["risk_level"] == "HIGH"

    engine.dispose()


def test_telegram_auto_execute_sends_pending_card_and_email_summary(
    isolated_notification_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
):
    from services.notification_service import email_channel

    email_channel.clear_profile_email_cache()
    notif_main._notified_hitl_action_ids.clear()
    sent_tg_messages: list[dict[str, Any]] = []
    google_calls: list[tuple[str, str]] = []

    class FakeAsyncClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "FakeAsyncClient":
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def post(self, url: str, json: dict[str, Any] | None = None, **kwargs: Any) -> _MockResponse:
            if "/api/v1/ops/run" in url:
                return _MockResponse(
                    {
                        "supervisor_output": "הכנתי את המייל ושלחתי לאישור בלחיצה.",
                        "executed_actions": [],
                        "pending_actions": [
                            {
                                "action_id": "act_mail_99",
                                "agent_name": "GmailTriageAgent",
                                "action_type": "gmail_send",
                                "summary": "שליחת מייל אל boss@company.io",
                            }
                        ],
                    }
                )
            return _MockResponse({"ok": True})

    def fake_google_api_request(
        method: str,
        url: str,
        token_path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        timeout: float = 15.0,
    ) -> httpx.Response:
        google_calls.append((method, url))
        if url.endswith("/users/me/profile"):
            return httpx.Response(200, json={"emailAddress": "owner@example.com"}, request=httpx.Request(method, url))
        return httpx.Response(200, json={"id": "gmail_msg_42"}, request=httpx.Request(method, url))

    async def fake_send_safe(chat_id: str, text: str, reply_markup: dict[str, Any] | None = None) -> None:
        sent_tg_messages.append({"chat_id": chat_id, "text": text, "reply_markup": reply_markup})

    monkeypatch.setattr(notif_main.httpx, "AsyncClient", FakeAsyncClient)
    monkeypatch.setattr(notif_main, "_telegram_send_safe", fake_send_safe)
    monkeypatch.setattr(email_channel, "google_api_request", fake_google_api_request)
    monkeypatch.setattr(notif_main.settings, "telegram_auto_execute", True)
    monkeypatch.setattr(notif_main.settings, "telegram_chat_id", "12345")
    monkeypatch.setattr(notif_main.settings, "telegram_email_notifications_enabled", True)
    monkeypatch.setattr(notif_main.settings, "telegram_notification_email", "")
    monkeypatch.setattr(notif_main.settings, "use_real_mcp", True)

    resp = isolated_notification_client.post(
        "/api/v1/notifications/telegram/callback",
        json={"message": {"chat": {"id": 12345}, "text": "שלח מייל לבוס"}},
    )
    assert resp.status_code == 200
    assert resp.json()["pending_actions_count"] == 1

    # HITL Approve/Reject card was sent despite telegram_auto_execute=True
    cards = [m for m in sent_tg_messages if m["reply_markup"] is not None]
    assert len(cards) == 1
    assert "act_mail_99" in cards[0]["text"]

    # Automatic email summary was sent via Gmail API to the auto-resolved profile address
    assert ("GET", "https://gmail.googleapis.com/gmail/v1/users/me/profile") in google_calls
    assert ("POST", "https://gmail.googleapis.com/gmail/v1/users/me/messages/send") in google_calls
    email_records = notif_main.dispatcher.get_history(channel="email")
    assert len(email_records) == 1
    assert email_records[0].mode == "live"
    assert email_records[0].delivered is True
    assert email_records[0].payload["to"] == "owner@example.com"
    assert email_records[0].payload["message_id"] == "gmail_msg_42"

    # /email off toggles automatic email notifications off
    toggle_resp = isolated_notification_client.post(
        "/api/v1/notifications/telegram/callback",
        json={"message": {"chat": {"id": 12345}, "text": "/email off"}},
    )
    assert toggle_resp.status_code == 200
    assert toggle_resp.json()["email_notifications_enabled"] is False
    assert notif_main.settings.telegram_email_notifications_enabled is False


def test_email_channel_auto_retries_on_gmail_429(monkeypatch: pytest.MonkeyPatch):
    from services.notification_service import email_channel

    email_channel.clear_profile_email_cache()
    assert email_channel.parse_retry_after_seconds("", "12") == 12.0

    attempts = {"count": 0}

    def fake_google_api_request(
        method: str,
        url: str,
        token_path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        timeout: float = 15.0,
    ) -> httpx.Response:
        attempts["count"] += 1
        if attempts["count"] == 1:
            return httpx.Response(
                429,
                text='{"error":{"message":"User-rate limit exceeded. Retry after 2026-12-02T08:48:59.132Z"}}',
                headers={"Retry-After": "1"},
                request=httpx.Request(method, url),
            )
        return httpx.Response(200, json={"id": "msg_after_retry"}, request=httpx.Request(method, url))

    async def fast_sleep(_delay: float) -> None:
        return None

    monkeypatch.setattr(email_channel, "google_api_request", fake_google_api_request)
    monkeypatch.setattr(email_channel.asyncio, "sleep", fast_sleep)

    cfg = NotificationSettings(
        use_real_mcp=True,
        telegram_email_notifications_enabled=True,
        telegram_notification_email="owner@example.com",
    )
    disp = notif_channels.NotificationDispatcher(cfg)

    async def _run() -> None:
        first = await email_channel.send_telegram_action_email(
            settings=cfg,
            dispatcher=disp,
            event_type="telegram.task.completed",
            subject="Retry test",
            body="Testing 429 auto-retry",
        )
        assert first is not None
        assert first.delivered is False
        assert first.payload["retry_scheduled"] is True
        if email_channel._retry_tasks:
            await asyncio.gather(*list(email_channel._retry_tasks))

    asyncio.run(_run())
    assert attempts["count"] == 2
    assert len(disp.history) == 2
    assert disp.history[-1].delivered is True
    assert disp.history[-1].payload["message_id"] == "msg_after_retry"
    assert disp.history[-1].payload["retry_attempt"] == 2


def test_telegram_approve_uploads_drive_pdf_and_includes_link_in_email(monkeypatch):
    from services.notification_service import drive_pdf
    from services.notification_service import main as notif_main

    captured: dict[str, object] = {}

    async def fake_forward(action_id: str, approve: bool, note: str):
        return {
            "action_id": action_id,
            "action_type": "github_pr_review",
            "summary": "סקירת PR #20",
            "status": "executed",
            "execution_result": {"url": "https://github.com/org/repo/pull/20#review"},
        }

    def fake_upload_pdf_sync(settings, action_id: str, hitl_response: dict):
        captured["pdf_action_id"] = action_id
        return {
            "uploaded": True,
            "file_id": "drv_pdf_123",
            "name": f"DevWorkspace-Action-{action_id}.pdf",
            "url": "https://drive.google.com/file/d/drv_pdf_123/view",
        }

    async def fake_send_email(*, settings, dispatcher, event_type, subject, body, action_id=None):
        captured["email_subject"] = subject
        captured["email_body"] = body
        return None

    async def fake_tg_post(method: str, payload: dict):
        captured.setdefault("tg_calls", []).append((method, payload))  # type: ignore[union-attr]
        return {"ok": True}

    monkeypatch.setattr(notif_main, "_forward_decision_to_hitl", fake_forward)
    monkeypatch.setattr(drive_pdf, "_upload_pdf_sync", fake_upload_pdf_sync)
    monkeypatch.setattr(notif_main, "send_telegram_action_email", fake_send_email)
    monkeypatch.setattr(notif_main, "_telegram_api_post", fake_tg_post)
    monkeypatch.setattr(notif_main.settings, "use_real_mcp", True)
    monkeypatch.setattr(notif_main.settings, "telegram_pdf_on_approve_enabled", True)

    res = asyncio.run(
        notif_main._process_telegram_callback_query(
            {
                "id": "cb_pdf_1",
                "data": "approve:act_pdf_99",
                "message": {"chat": {"id": 123456}},
            }
        )
    )
    assert res["ok"] is True
    assert res["drive_pdf"]["file_id"] == "drv_pdf_123"
    assert captured["pdf_action_id"] == "act_pdf_99"
    assert "https://drive.google.com/file/d/drv_pdf_123/view" in str(captured["email_body"])
    send_msgs = [p for m, p in captured["tg_calls"] if m == "sendMessage"]  # type: ignore[misc]
    assert any("https://drive.google.com/file/d/drv_pdf_123/view" in m["text"] for m in send_msgs)

    # Ensure drive_upload_pdf action does not trigger a duplicate PDF upload
    skipped = asyncio.run(
        drive_pdf.upload_approved_action_pdf(
            settings=notif_main.settings,
            action_id="dup_1",
            hitl_response={"action_type": "drive_upload_pdf"},
        )
    )
    assert skipped is None


def test_notification_debouncer_aggregates_similar_alerts_within_60s_window():
    now = [1000.0]
    debouncer = notif_channels.NotificationDebouncer(
        window_seconds=60.0,
        redis_enabled=False,
        clock=lambda: now[0],
    )
    cfg = NotificationSettings()
    disp = notif_channels.NotificationDispatcher(cfg, debouncer=debouncer)

    # 3 CI failure alerts for the same repo within 60s should all be buffered
    r1 = asyncio.run(
        disp.dispatch(
            text="CI failed on acme/api (run #101): AssertionError in test_auth",
            event_type="ci.diagnosis.ready",
            title="CI Failure",
            channels=["telegram", "slack"],
            debounce_key="ci:acme/api",
        )
    )
    now[0] = 1020.0
    r2 = asyncio.run(
        disp.dispatch(
            text="CI failed on acme/api (run #102): AssertionError in test_auth",
            event_type="ci.diagnosis.ready",
            title="CI Failure",
            channels=["telegram", "slack"],
            debounce_key="ci:acme/api",
        )
    )
    now[0] = 1045.0
    r3 = asyncio.run(
        disp.dispatch(
            text="CI failed on acme/api (run #103): Timeout in test_db",
            event_type="ci.diagnosis.ready",
            title="CI Failure",
            channels=["telegram", "slack"],
            debounce_key="ci:acme/api",
        )
    )
    assert r1 == [] and r2 == [] and r3 == []
    assert disp.history == []
    assert debouncer.pending_count("ci:acme/api") == 3

    # Still within 60s window -> flush_debounced sends nothing
    now[0] = 1059.0
    assert asyncio.run(disp.flush_debounced()) == []

    # After 60s window elapses -> sends ONE consolidated alert per channel
    now[0] = 1061.0
    flushed = asyncio.run(disp.flush_debounced())
    assert len(flushed) == 2
    by_ch = {rec.channel: rec for rec in flushed}
    assert set(by_ch.keys()) == {"telegram", "slack"}
    assert "3 events in 60s" in by_ch["telegram"].payload["text"]
    assert "ci:acme/api" in by_ch["telegram"].payload["text"]
    assert by_ch["telegram"].mode == "dry_run"
    assert "3 events in 60s" in by_ch["slack"].payload["text"]
    assert by_ch["slack"].mode == "dry_run"
    assert debouncer.pending_count() == 0


def test_notification_debouncer_uses_redis_when_available():
    class FakeRedis:
        def __init__(self) -> None:
            self.lists: dict[str, list[str]] = {}
            self.ttls: dict[str, int] = {}

        def rpush(self, key: str, value: str) -> int:
            self.lists.setdefault(key, []).append(value)
            return len(self.lists[key])

        def expire(self, key: str, ttl: int) -> bool:
            self.ttls[key] = ttl
            return True

        def lrange(self, key: str, start: int, end: int) -> list[str]:
            items = self.lists.get(key, [])
            return items[start:] if end == -1 else items[start : end + 1]

        def delete(self, key: str) -> int:
            return 1 if self.lists.pop(key, None) is not None else 0

    now = [500.0]
    fake_redis = FakeRedis()
    debouncer = notif_channels.NotificationDebouncer(
        window_seconds=60.0,
        redis_client=fake_redis,
        clock=lambda: now[0],
    )
    assert debouncer.backend == "redis"

    res1 = debouncer.record(debounce_key="ci:org/web", text="Build #1 failed", event_type="ci.failure")
    res2 = debouncer.record(debounce_key="ci:org/web", text="Build #2 failed", event_type="ci.failure")
    assert res1.backend == "redis" and res1.is_first is True and res1.count == 1
    assert res2.backend == "redis" and res2.is_first is False and res2.count == 2
    assert fake_redis.ttls["notif:debounce:ci:org/web"] >= 60

    now[0] = 561.0
    consolidated = debouncer.flush_key("ci:org/web")
    assert consolidated is not None
    assert consolidated.count == 2
    assert "Build #1 failed" in consolidated.text and "Build #2 failed" in consolidated.text
    assert "notif:debounce:ci:org/web" not in fake_redis.lists


def test_hitl_dry_run_preview_renders_in_telegram_and_slack_cards(
    isolated_notification_client: TestClient,
):
    notif_main._notified_hitl_action_ids.clear()
    asyncio.run(
        notif_main.event_bus.publish(
            topic=TOPIC_HITL_ACTION_REQUESTED,
            event_type="hitl.action.requested",
            key="act_dry_77",
            payload={
                "action_id": "act_dry_77",
                "agent_name": "GmailTriageAgent",
                "action_type": "gmail_send",
                "summary": "Send incident update to stakeholders",
                "dry_run_preview": {
                    "to": "cto@company.io",
                    "subject": "Incident #42 Resolved",
                    "body_preview": "All services are back to healthy state.",
                },
            },
        )
    )

    hist_resp = isolated_notification_client.get("/api/v1/notifications/history")
    assert hist_resp.status_code == 200
    by_channel = {item["channel"]: item for item in hist_resp.json()["notifications"]}
    assert set(by_channel.keys()) == {"telegram", "slack"}

    tg_text = by_channel["telegram"]["payload"]["text"]
    assert "Dry-Run" in tg_text
    assert "cto@company.io" in tg_text
    assert "Incident #42 Resolved" in tg_text

    slack_blocks = by_channel["slack"]["payload"]["blocks"]
    preview_blocks = [b for b in slack_blocks if b.get("block_id") == "dry_run_act_dry_77"]
    assert len(preview_blocks) == 1
    assert "Dry-Run Preview" in preview_blocks[0]["text"]["text"]
    assert "cto@company.io" in preview_blocks[0]["text"]["text"]
    assert "Incident #42 Resolved" in preview_blocks[0]["text"]["text"]
