import httpx
import pytest

from services.scheduler_service.config import SchedulerSettings
from services.scheduler_service.github_pr_watcher import run_github_pr_watch


@pytest.mark.asyncio
async def test_github_pr_watch_skips_without_token() -> None:
    settings = SchedulerSettings(github_personal_access_token="github_pat_xxx")
    async with httpx.AsyncClient() as client:
        res = await run_github_pr_watch(client, {}, settings)
    assert res["mode"] == "skipped"
    assert res["reason"] == "missing_github_token"


@pytest.mark.asyncio
async def test_github_pr_watch_discovers_and_deduplicates_across_repos(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        calls.append(f"{request.method} {url}")
        if url == "https://api.github.com/user":
            return httpx.Response(200, json={"login": "IDAN2468D"})
        if url.startswith("https://api.github.com/search/issues"):
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "number": 7,
                            "title": "Add payment retry",
                            "html_url": "https://github.com/IDAN2468D/another-repo/pull/7",
                            "repository_url": "https://api.github.com/repos/IDAN2468D/another-repo",
                            "user": {"login": "IDAN2468D"},
                        }
                    ]
                },
            )
        if url.endswith("/api/v1/ops/run"):
            return httpx.Response(200, json={"supervisor_output": "PR looks good"})
        if url.endswith("/api/v1/notifications/test"):
            return httpx.Response(200, json={"dispatched": 1})
        if url.endswith("/api/v1/hitl/enqueue"):
            return httpx.Response(200, json={"action_id": "act-123"})
        if url.endswith("/api/v1/hitl/act-123/decide"):
            return httpx.Response(200, json={"status": "executed"})
        return httpx.Response(404)

    monkeypatch.setattr(
        "services.scheduler_service.github_pr_watcher.load_google_access_token",
        lambda _path: None,
    )
    settings = SchedulerSettings(github_personal_access_token="github_pat_real_token_123")
    payload: dict = {"notify_email": "idankzm@gmail.com"}

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        first = await run_github_pr_watch(client, payload, settings)
        second = await run_github_pr_watch(client, payload, settings)

    assert first["mode"] == "live"
    assert first["owner"] == "IDAN2468D"
    assert len(first["processed"]) == 1
    assert first["processed"][0]["pr"] == "IDAN2468D/another-repo#7"
    assert first["processed"][0]["telegram"] is True
    assert first["processed"][0]["gmail"] is True
    assert "IDAN2468D/another-repo#7" in payload["seen_prs"]
    assert second["processed"] == []


@pytest.mark.asyncio
async def test_github_pr_watch_retriggers_on_new_push_updated_at(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    updated_timestamps = ["2026-12-01T21:00:00Z", "2026-12-01T21:00:00Z", "2026-12-01T21:15:00Z"]
    idx = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.startswith("https://api.github.com/search/issues"):
            ts = updated_timestamps[min(idx["n"], len(updated_timestamps) - 1)]
            idx["n"] += 1
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "number": 12,
                            "title": "Continuous PR checks",
                            "html_url": "https://github.com/IDAN2468D/repo/pull/12",
                            "repository_url": "https://api.github.com/repos/IDAN2468D/repo",
                            "user": {"login": "IDAN2468D"},
                            "updated_at": ts,
                        }
                    ]
                },
            )
        if url.endswith("/api/v1/ops/run"):
            return httpx.Response(200, json={"supervisor_output": "Reviewed latest push"})
        if url.endswith("/api/v1/notifications/test"):
            return httpx.Response(200, json={"dispatched": 1})
        return httpx.Response(404)

    monkeypatch.setattr(
        "services.scheduler_service.github_pr_watcher.load_google_access_token",
        lambda _path: None,
    )
    settings = SchedulerSettings(github_personal_access_token="github_pat_real_token_123")
    payload: dict = {"owner": "IDAN2468D"}

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        first = await run_github_pr_watch(client, payload, settings)
        second = await run_github_pr_watch(client, payload, settings)
        third = await run_github_pr_watch(client, payload, settings)

    assert len(first["processed"]) == 1
    assert second["processed"] == []
    assert len(third["processed"]) == 1
    assert third["processed"][0]["telegram"] is True
    assert payload["seen_pr_updates"]["IDAN2468D/repo#12"] == "2026-12-01T21:15:00Z"
