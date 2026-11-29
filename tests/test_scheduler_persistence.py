import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from services.scheduler_service import db as scheduler_db
from services.scheduler_service import main as scheduler_main
from services.scheduler_service.cron import (
    CronError,
    cron_matches,
    is_cron_due,
    is_valid_cron,
    parse_cron,
    validate_cron,
)


class _MockResponse:
    def __init__(self, json_data: dict[str, Any], status_code: int = 200) -> None:
        self._json_data = json_data
        self.status_code = status_code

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
def isolated_persistent_db(tmp_path: Path):
    db_file = tmp_path / "scheduler_persistence_test.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    original_url = scheduler_db.settings.database_url

    scheduler_db.configure_database(db_url)
    scheduler_main.event_bus.published_events.clear()
    scheduler_main.event_bus._local_subscribers.clear()

    yield db_url

    scheduler_db.configure_database(original_url)


# ---------------------------------------------------------------------------
# Cron unit tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "expr",
    [
        "* * * * *",
        "0 8 * * 0-4",
        "*/15 * * * *",
        "0 9,18 * * 1-5",
        "0-30/10 6-22/2 * * *",
        "30 14 1,15 1-6 7",
        "  5   10  *   *   0,6  ",
    ],
)
def test_cron_valid_expressions(expr: str):
    assert is_valid_cron(expr) is True
    normalized = validate_cron(expr)
    assert len(normalized.split(" ")) == 5


@pytest.mark.parametrize(
    "expr",
    [
        "",
        "* * * *",
        "* * * * * *",
        "60 * * * *",
        "* 24 * * *",
        "* * 0 * *",
        "* * 32 * *",
        "* * * 0 *",
        "* * * 13 *",
        "* * * * 8",
        "*/0 * * * *",
        "*/-5 * * * *",
        "*/abc * * * *",
        "10-5 * * * *",
        "1,,2 * * * *",
        "abc * * * *",
    ],
)
def test_cron_invalid_expressions(expr: str):
    assert is_valid_cron(expr) is False
    with pytest.raises(CronError):
        validate_cron(expr)


def test_cron_day_of_week_sunday_seven_normalized():
    parsed = parse_cron("0 8 * * 5-7")
    assert parsed.days_of_week == frozenset({5, 6, 0})


def test_cron_matches_morning_brief_sun_to_thu():
    expr = "0 8 * * 0-4"
    # 2026-04-05 is Sunday, 2026-04-09 is Thursday, 2026-04-10 is Friday, 2026-04-11 is Saturday
    sunday_0800 = datetime(2026, 4, 5, 8, 0, tzinfo=UTC)
    thursday_0800 = datetime(2026, 4, 9, 8, 0, tzinfo=UTC)
    friday_0800 = datetime(2026, 4, 10, 8, 0, tzinfo=UTC)
    saturday_0800 = datetime(2026, 4, 11, 8, 0, tzinfo=UTC)
    sunday_0801 = datetime(2026, 4, 5, 8, 1, tzinfo=UTC)

    assert cron_matches(expr, sunday_0800) is True
    assert cron_matches(expr, thursday_0800) is True
    assert cron_matches(expr, friday_0800) is False
    assert cron_matches(expr, saturday_0800) is False
    assert cron_matches(expr, sunday_0801) is False


def test_is_cron_due_prevents_duplicate_same_minute_run():
    expr = "*/15 * * * *"
    now = datetime(2026, 4, 5, 9, 30, 15, tzinfo=UTC)

    assert is_cron_due(expr, now, last_run_at=None) is True
    assert is_cron_due(expr, now, last_run_at=datetime(2026, 4, 5, 9, 30, 2, tzinfo=UTC)) is False
    assert is_cron_due(expr, now, last_run_at=datetime(2026, 4, 5, 9, 15, 0, tzinfo=UTC)) is True
    assert is_cron_due(expr, datetime(2026, 4, 5, 9, 31, 0, tzinfo=UTC), last_run_at=None) is False


def test_is_job_due_supports_cron_and_interval():
    now = datetime(2026, 4, 5, 8, 0, 10, tzinfo=UTC)
    cron_job = scheduler_main.ScheduledJobResponse(
        job_id="cron_test",
        name="Cron Test",
        job_type="ops_run",
        interval_minutes=1440,
        cron_expression="0 8 * * 0-4",
        enabled=True,
    )
    assert scheduler_main.is_job_due(cron_job, now) is True

    cron_job_already_ran = cron_job.model_copy(
        update={"last_run_at": datetime(2026, 4, 5, 8, 0, 1, tzinfo=UTC)}
    )
    assert scheduler_main.is_job_due(cron_job_already_ran, now) is False

    disabled_job = cron_job.model_copy(update={"enabled": False})
    assert scheduler_main.is_job_due(disabled_job, now) is False

    interval_job = scheduler_main.ScheduledJobResponse(
        job_id="interval_test",
        name="Interval Test",
        job_type="drive_rag_sync",
        interval_minutes=60,
        cron_expression=None,
        enabled=True,
        last_run_at=datetime(2026, 4, 5, 7, 30, 0, tzinfo=UTC),
    )
    assert scheduler_main.is_job_due(interval_job, now) is False
    assert (
        scheduler_main.is_job_due(interval_job, datetime(2026, 4, 5, 8, 30, 0, tzinfo=UTC))
        is True
    )


# ---------------------------------------------------------------------------
# Persistence, API, and run history tests
# ---------------------------------------------------------------------------


def test_default_seeding_and_idempotency(isolated_persistent_db: str):
    with TestClient(scheduler_main.app) as client:
        resp = client.get("/api/v1/scheduler/jobs")
        assert resp.status_code == 200
        jobs = {j["job_id"]: j for j in resp.json()}
        assert set(jobs.keys()) == {"morning_brief", "drive_rag_sync"}
        assert jobs["morning_brief"]["cron_expression"] == "0 8 * * 0-4"
        assert jobs["drive_rag_sync"]["cron_expression"] is None

        # Delete one default job and restart app -> should NOT re-seed since DB is non-empty
        del_resp = client.delete("/api/v1/scheduler/jobs/drive_rag_sync")
        assert del_resp.status_code == 200

    scheduler_db.configure_database(isolated_persistent_db)
    with TestClient(scheduler_main.app) as client2:
        resp2 = client2.get("/api/v1/scheduler/jobs")
        assert resp2.status_code == 200
        job_ids = {j["job_id"] for j in resp2.json()}
        assert job_ids == {"morning_brief"}


def test_create_job_cron_validation(isolated_persistent_db: str):
    with TestClient(scheduler_main.app) as client:
        valid_resp = client.post(
            "/api/v1/scheduler/jobs",
            json={
                "job_id": "nightly_audit",
                "name": "Nightly Audit",
                "job_type": "ops_run",
                "interval_minutes": 1440,
                "cron_expression": "  30 23 * * 0-4 ",
                "payload": {"prompt": "Run nightly audit"},
            },
        )
        assert valid_resp.status_code == 200
        body = valid_resp.json()
        assert body["cron_expression"] == "30 23 * * 0-4"

        invalid_resp = client.post(
            "/api/v1/scheduler/jobs",
            json={
                "job_id": "bad_cron_job",
                "name": "Bad Cron Job",
                "job_type": "ops_run",
                "interval_minutes": 60,
                "cron_expression": "99 99 * * *",
            },
        )
        assert invalid_resp.status_code == 422


def test_persistence_across_reload_and_run_history(
    isolated_persistent_db: str,
    monkeypatch: pytest.MonkeyPatch,
):
    call_counter = {"count": 0}

    class FakeHttpClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "FakeHttpClient":
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def post(self, url: str, json: dict[str, Any] | None = None) -> _MockResponse:
            call_counter["count"] += 1
            if call_counter["count"] == 1:
                return _MockResponse({"supervisor_output": "Run #1 ok", "pending_actions": []})
            raise httpx.ConnectError("Ops service temporarily unavailable")

    monkeypatch.setattr(scheduler_main.httpx, "AsyncClient", FakeHttpClient)

    with TestClient(scheduler_main.app) as client:
        create_resp = client.post(
            "/api/v1/scheduler/jobs",
            json={
                "job_id": "persisted_cron_job",
                "name": "Persisted Cron Job",
                "job_type": "ops_run",
                "interval_minutes": 60,
                "cron_expression": "*/15 * * * *",
                "payload": {"prompt": "Check CI status"},
            },
        )
        assert create_resp.status_code == 200

        # Initially no runs
        empty_runs = client.get("/api/v1/scheduler/jobs/persisted_cron_job/runs")
        assert empty_runs.status_code == 200
        assert empty_runs.json() == []

        # Trigger #1 -> succeeds
        run1 = client.post("/api/v1/scheduler/jobs/persisted_cron_job/trigger")
        assert run1.status_code == 200
        assert run1.json()["last_status"] == "succeeded"

        # Brief pause so timestamps are strictly ordered
        time.sleep(0.02)

        # Trigger #2 -> fails
        run2 = client.post("/api/v1/scheduler/jobs/persisted_cron_job/trigger")
        assert run2.status_code == 200
        assert run2.json()["last_status"] == "failed"

    # Simulate service reload by disposing and recreating SQLAlchemy engine on the same SQLite DB
    scheduler_db.configure_database(isolated_persistent_db)

    with TestClient(scheduler_main.app) as reloaded_client:
        jobs_resp = reloaded_client.get("/api/v1/scheduler/jobs")
        assert jobs_resp.status_code == 200
        by_id = {j["job_id"]: j for j in jobs_resp.json()}
        assert "persisted_cron_job" in by_id
        persisted = by_id["persisted_cron_job"]
        assert persisted["cron_expression"] == "*/15 * * * *"
        assert persisted["last_status"] == "failed"
        assert "temporarily unavailable" in persisted["last_result"]["error"]

        runs_resp = reloaded_client.get("/api/v1/scheduler/jobs/persisted_cron_job/runs")
        assert runs_resp.status_code == 200
        runs = runs_resp.json()
        assert len(runs) == 2
        # Newest first: run #2 (failed) then run #1 (succeeded)
        assert runs[0]["status"] == "failed"
        assert "temporarily unavailable" in (runs[0]["error"] or "")
        assert runs[0]["finished_at"] is not None
        assert runs[1]["status"] == "succeeded"
        assert runs[1]["error"] is None
        assert runs[1]["result"]["supervisor_output"] == "Run #1 ok"

        # Limit parameter works
        limited = reloaded_client.get(
            "/api/v1/scheduler/jobs/persisted_cron_job/runs", params={"limit": 1}
        )
        assert limited.status_code == 200
        assert len(limited.json()) == 1
        assert limited.json()[0]["status"] == "failed"

        # Unknown job returns 404
        missing_runs = reloaded_client.get("/api/v1/scheduler/jobs/does_not_exist/runs")
        assert missing_runs.status_code == 404

        # Deleting job cleans up runs
        del_resp = reloaded_client.delete("/api/v1/scheduler/jobs/persisted_cron_job")
        assert del_resp.status_code == 200
        after_del = reloaded_client.get("/api/v1/scheduler/jobs/persisted_cron_job/runs")
        assert after_del.status_code == 404
