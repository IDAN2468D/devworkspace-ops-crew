import base64
import hashlib
import hmac
import json
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from services.api_gateway import main as gateway_main
from services.api_gateway.webhooks import verify_github_signature
from shared.events import (
    ALL_TOPICS,
    TOPIC_NOTIFICATION_SENT,
    TOPIC_WEBHOOK_GITHUB_RECEIVED,
    TOPIC_WEBHOOK_GMAIL_RECEIVED,
)
from shared.schemas import CreateScheduledJobRequest, OpsRunRequest, ScheduledJob


def _sign_github(body: bytes, secret: str) -> str:
    return "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


@pytest.fixture()
def gateway_client(monkeypatch: pytest.MonkeyPatch):
    gateway_main.event_bus.published_events.clear()
    gateway_main.event_bus._local_subscribers.clear()
    monkeypatch.setattr(gateway_main.settings, "github_webhook_secret", "")
    monkeypatch.setattr(gateway_main.settings, "gmail_webhook_token", "")
    monkeypatch.setattr(gateway_main.settings, "webhook_auto_triage", False)
    monkeypatch.setattr(gateway_main.settings, "auth_required", False)
    with TestClient(gateway_main.app) as client:
        yield client


def test_verify_github_signature_helper():
    secret = "super-secret-key"
    body = b'{"action":"opened"}'
    valid_sig = _sign_github(body, secret)

    assert verify_github_signature(body, valid_sig, secret) is True
    assert verify_github_signature(body, "sha256=deadbeef", secret) is False
    assert verify_github_signature(body, None, secret) is False
    assert verify_github_signature(body, valid_sig.replace("sha256=", ""), secret) is False
    assert verify_github_signature(b'{"action":"closed"}', valid_sig, secret) is False
    assert verify_github_signature(body, valid_sig, "") is False


def test_github_webhook_rejects_invalid_and_missing_hmac(
    gateway_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(gateway_main.settings, "github_webhook_secret", "gh-secret-123")
    payload = json.dumps({"action": "completed"}).encode("utf-8")

    # Missing signature
    resp_missing = gateway_client.post(
        "/api/v1/webhooks/github",
        content=payload,
        headers={"Content-Type": "application/json", "X-GitHub-Event": "ping"},
    )
    assert resp_missing.status_code == 401

    # Wrong signature
    resp_bad = gateway_client.post(
        "/api/v1/webhooks/github",
        content=payload,
        headers={
            "Content-Type": "application/json",
            "X-GitHub-Event": "ping",
            "X-Hub-Signature-256": _sign_github(payload, "wrong-secret"),
        },
    )
    assert resp_bad.status_code == 401
    assert len(gateway_main.event_bus.published_events) == 0


def test_github_webhook_workflow_run_failure_with_valid_hmac(
    gateway_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
):
    secret = "gh-secret-123"
    monkeypatch.setattr(gateway_main.settings, "github_webhook_secret", secret)

    payload_dict = {
        "action": "completed",
        "repository": {"full_name": "acme/ops-crew"},
        "workflow_run": {
            "id": 98765,
            "name": "CI Tests",
            "head_branch": "main",
            "conclusion": "failure",
            "html_url": "https://github.com/acme/ops-crew/actions/runs/98765",
        },
    }
    raw_body = json.dumps(payload_dict).encode("utf-8")

    resp = gateway_client.post(
        "/api/v1/webhooks/github",
        content=raw_body,
        headers={
            "Content-Type": "application/json",
            "X-GitHub-Event": "workflow_run",
            "X-GitHub-Delivery": "deliv-wf-1",
            "X-Hub-Signature-256": _sign_github(raw_body, secret),
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "accepted"
    assert data["event"] == "workflow_run"
    assert data["triage_kind"] == "workflow_run_failure"
    assert data["repository"] == "acme/ops-crew"
    assert data["auto_triage_triggered"] is False

    assert len(gateway_main.event_bus.published_events) == 1
    topic, event = gateway_main.event_bus.published_events[0]
    assert topic == TOPIC_WEBHOOK_GITHUB_RECEIVED
    assert event.payload["triage_kind"] == "workflow_run_failure"
    assert event.payload["details"]["run_id"] == 98765


def test_github_webhook_pull_request_opened_and_synchronize(gateway_client: TestClient):
    for action in ("opened", "synchronize"):
        payload_dict = {
            "action": action,
            "number": 42,
            "repository": {"full_name": "acme/ops-crew"},
            "pull_request": {
                "number": 42,
                "title": "Add webhooks gateway",
                "html_url": "https://github.com/acme/ops-crew/pull/42",
                "user": {"login": "octocat"},
                "head": {"ref": "feat/webhooks"},
                "base": {"ref": "main"},
            },
        }
        resp = gateway_client.post(
            "/api/v1/webhooks/github",
            json=payload_dict,
            headers={
                "X-GitHub-Event": "pull_request",
                "X-GitHub-Delivery": f"deliv-pr-{action}",
            },
        )
        assert resp.status_code == 200
        assert resp.json()["triage_kind"] == f"pull_request_{action}"

    assert len(gateway_main.event_bus.published_events) == 2
    topics = [t for t, _ in gateway_main.event_bus.published_events]
    assert topics == [TOPIC_WEBHOOK_GITHUB_RECEIVED, TOPIC_WEBHOOK_GITHUB_RECEIVED]


def test_github_webhook_auto_triage_success_and_graceful_failure(
    gateway_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(gateway_main.settings, "webhook_auto_triage", True)
    captured_calls: list[dict[str, Any]] = []

    async def fake_post_ok(self, url: str, **kwargs: Any) -> httpx.Response:
        captured_calls.append({"url": url, "json": kwargs.get("json")})
        return httpx.Response(200, json={"supervisor_output": "ok", "pending_actions": []})

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post_ok)

    pr_payload = {
        "action": "opened",
        "number": 7,
        "repository": {"full_name": "acme/ops-crew"},
        "pull_request": {"number": 7, "title": "Fix bug"},
    }
    resp_ok = gateway_client.post(
        "/api/v1/webhooks/github",
        json=pr_payload,
        headers={"X-GitHub-Event": "pull_request", "X-GitHub-Delivery": "deliv-triage-1"},
    )
    assert resp_ok.status_code == 200
    assert resp_ok.json()["auto_triage_triggered"] is True
    assert len(captured_calls) == 1
    assert captured_calls[0]["url"].endswith("/api/v1/ops/run")
    assert "Fix bug" in captured_calls[0]["json"]["prompt"]

    # Now simulate unreachable ops-agent-service; webhook must still ack 200
    async def fake_post_fail(self, url: str, **kwargs: Any) -> httpx.Response:
        raise httpx.ConnectError("Connection refused")

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post_fail)
    resp_degraded = gateway_client.post(
        "/api/v1/webhooks/github",
        json=pr_payload,
        headers={"X-GitHub-Event": "pull_request", "X-GitHub-Delivery": "deliv-triage-2"},
    )
    assert resp_degraded.status_code == 200
    body = resp_degraded.json()
    assert body["status"] == "accepted"
    assert body["auto_triage_triggered"] is False
    assert "Connection refused" in body["auto_triage_error"]


def test_gmail_webhook_pubsub_decode_and_token_validation(
    gateway_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(gateway_main.settings, "gmail_webhook_token", "gmail-tok-999")

    pubsub_inner = {"emailAddress": "ops@example.com", "historyId": 123456}
    encoded_data = base64.b64encode(json.dumps(pubsub_inner).encode("utf-8")).decode("ascii")
    envelope = {
        "message": {
            "data": encoded_data,
            "messageId": "msg-001",
            "publishTime": "2026-11-29T10:00:00Z",
        },
        "subscription": "projects/demo/subscriptions/gmail-push",
    }

    # Missing / wrong token -> 401
    resp_unauth = gateway_client.post("/api/v1/webhooks/gmail", json=envelope)
    assert resp_unauth.status_code == 401

    resp_wrong = gateway_client.post(
        "/api/v1/webhooks/gmail",
        json=envelope,
        headers={"X-Webhook-Token": "wrong-token"},
    )
    assert resp_wrong.status_code == 401

    # Valid token -> 200 + Kafka event published
    resp_ok = gateway_client.post(
        "/api/v1/webhooks/gmail",
        json=envelope,
        headers={"X-Webhook-Token": "gmail-tok-999"},
    )
    assert resp_ok.status_code == 200
    data = resp_ok.json()
    assert data["status"] == "accepted"
    assert data["email_address"] == "ops@example.com"
    assert data["history_id"] == "123456"
    assert data["message_id"] == "msg-001"

    assert len(gateway_main.event_bus.published_events) == 1
    topic, event = gateway_main.event_bus.published_events[0]
    assert topic == TOPIC_WEBHOOK_GMAIL_RECEIVED
    assert event.payload["email_address"] == "ops@example.com"
    assert event.payload["history_id"] == "123456"


def test_gmail_webhook_rejects_malformed_pubsub_payload(gateway_client: TestClient):
    resp_missing = gateway_client.post("/api/v1/webhooks/gmail", json={"subscription": "sub"})
    assert resp_missing.status_code == 400

    resp_bad_b64 = gateway_client.post(
        "/api/v1/webhooks/gmail",
        json={"message": {"data": "not-valid-json-base64!!!"}},
    )
    assert resp_bad_b64.status_code == 400


def test_gateway_routes_notifications_and_allows_public_callbacks(
    gateway_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
):
    assert (
        gateway_main._resolve_upstream("/api/v1/notifications/send")
        == gateway_main.settings.notification_service_url.rstrip("/")
    )

    monkeypatch.setattr(gateway_main.settings, "auth_required", True)
    proxied_urls: list[str] = []

    async def fake_request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        proxied_urls.append(url)
        return httpx.Response(200, json={"ok": True}, headers={"content-type": "application/json"})

    monkeypatch.setattr(httpx.AsyncClient, "request", fake_request)

    # Public notification callbacks must bypass JWT requirement
    for path in (
        "/api/v1/notifications/telegram/callback",
        "/api/v1/notifications/slack/interactive",
    ):
        resp = gateway_client.post(path, json={"update_id": 1})
        assert resp.status_code == 200
        assert resp.json() == {"ok": True}

    assert all("notification-service:8007" in u for u in proxied_urls)

    # Non-public notification route still requires JWT when auth_required=True
    resp_private = gateway_client.post("/api/v1/notifications/send", json={"message": "hi"})
    assert resp_private.status_code == 401

    # Webhooks are mounted before catch-all proxy and bypass JWT
    resp_wh = gateway_client.post(
        "/api/v1/webhooks/github",
        json={"action": "ping"},
        headers={"X-GitHub-Event": "ping"},
    )
    assert resp_wh.status_code == 200
    assert resp_wh.json()["event"] == "ping"


def test_new_kafka_topics_and_schema_extensions():
    assert TOPIC_WEBHOOK_GITHUB_RECEIVED in ALL_TOPICS
    assert TOPIC_WEBHOOK_GMAIL_RECEIVED in ALL_TOPICS
    assert TOPIC_NOTIFICATION_SENT in ALL_TOPICS

    req = OpsRunRequest()
    assert req.session_id == "default"
    req_custom = OpsRunRequest(prompt="test", session_id="sess-42")
    assert req_custom.session_id == "sess-42"

    job = ScheduledJob(job_id="j1", name="Morning", job_type="morning_brief", interval_minutes=60)
    assert job.cron_expression is None
    create_req = CreateScheduledJobRequest(
        job_id="j2",
        name="Cron Job",
        job_type="ops_run",
        cron_expression="0 8 * * *",
    )
    assert create_req.cron_expression == "0 8 * * *"
