"""Offline tests for Phase 19 (webhook_ingestion_service, MCP, HITL & proxy)."""

from __future__ import annotations

import json
import time
from typing import Any

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from services.api_gateway import main as gateway_main
from services.hitl_service.handlers import WRITE_HANDLERS, build_dry_run_preview
from services.hitl_service.handlers_phase19 import (
    EXECUTED_PHASE19_ACTIONS,
    execute_webhook_dlq_replay,
)
from services.hitl_service.policy_engine import RiskLevel, policy_engine
from services.mcp_server_service.tools_registry import TOOL_REGISTRY, check_tool_role_permission
from services.mcp_server_service.tools_webhooks import (
    InMemoryWebhookIngestionClient,
    webhook_dlq_list,
    webhook_dlq_replay,
)
from services.webhook_ingestion_service.config import WebhookIngestionSettings
from services.webhook_ingestion_service.dedup import (
    InMemoryDedupStore,
    WebhookDedupStore,
    build_dedup_key,
)
from services.webhook_ingestion_service.dlq_replay import DLQReplayManager
from services.webhook_ingestion_service.main import create_app
from services.webhook_ingestion_service.verifiers import (
    compute_hmac_signature,
    verify_provider_signature,
)
from shared.events import KafkaEventBus
from shared.events_topics import (
    ALL_TOPICS,
    TOPIC_WEBHOOK_DLQ_REPLAYED,
    TOPIC_WEBHOOK_RECEIVED,
    TOPIC_WEBHOOK_REJECTED,
)
from shared.rbac import check_mcp_tool_permission, check_tool_rbac
from shared.schemas_phase19 import DLQEventRecord, DLQReplayRequest, WebhookEnvelope

SECRETS = {"github": "gh-p19", "gmail": "gm-p19", "alertmanager": "am-p19", "whatsapp": "wa-p19"}
SIG_HDR = {"github": "X-Hub-Signature-256", "gmail": "X-Gmail-Signature", "alertmanager": "X-Alertmanager-Signature", "whatsapp": "X-Hub-Signature-256"}


class _FakeAsyncRedis:
    def __init__(self, *, fail: bool = False) -> None:
        self.store: dict[str, tuple[str, int]] = {}
        self.fail = fail

    async def set(self, key: str, value: str, *, nx: bool = False, ex: int = 60) -> bool:
        if self.fail:
            raise ConnectionError("redis down")
        if nx and key in self.store:
            return False
        self.store[key] = (value, ex)
        return True

    async def exists(self, key: str) -> int:
        if self.fail:
            raise ConnectionError("redis down")
        return 1 if key in self.store else 0


def _make_svc() -> tuple[TestClient, KafkaEventBus, DLQReplayManager]:
    cfg = WebhookIngestionSettings(
        _env_file=None, github_webhook_secret=SECRETS["github"], gmail_webhook_secret=SECRETS["gmail"],
        alertmanager_webhook_secret=SECRETS["alertmanager"], whatsapp_webhook_secret=SECRETS["whatsapp"],
        kafka_enabled=False, redis_enabled=False, audit_service_url="",
    )
    bus = KafkaEventBus(service_name="webhook-test", enabled=False)
    dedup, dlq = WebhookDedupStore(redis_enabled=False), DLQReplayManager(bus, audit_service_url="")
    return TestClient(create_app(cfg=cfg, dedup=dedup, bus=bus, dlq=dlq)), bus, dlq


def test_kafka_topics_schemas_and_replay_cap() -> None:
    for topic in (TOPIC_WEBHOOK_RECEIVED, TOPIC_WEBHOOK_REJECTED, TOPIC_WEBHOOK_DLQ_REPLAYED):
        assert topic in ALL_TOPICS
    env = WebhookEnvelope(provider="github", delivery_id="d1", payload={"ok": True})
    assert env.provider == "github" and env.tenant_id == "default"
    with pytest.raises(ValueError):
        WebhookIngestionSettings(_env_file=None, webhook_replay_window_seconds=301)


@pytest.mark.parametrize("provider", ("github", "gmail", "alertmanager", "whatsapp"))
def test_hmac_signatures_and_anti_replay_window(provider: str) -> None:
    body, now, sec, hdr = json.dumps({"event": "ping", "p": provider}).encode(), 1_800_000_000.0, SECRETS[provider], SIG_HDR[provider]
    sig, ts_ok = compute_hmac_signature(body, sec), str(int(now))
    assert verify_provider_signature(provider, body, {hdr: sig, "X-Webhook-Timestamp": ts_ok}, secret=sec, now=now).valid
    assert not verify_provider_signature(provider, body, {hdr: compute_hmac_signature(body, "bad"), "X-Webhook-Timestamp": ts_ok}, secret=sec, now=now).valid
    assert verify_provider_signature(provider, body, {"X-Webhook-Timestamp": ts_ok}, secret=sec, now=now).reason == "missing_or_malformed_signature"
    # Boundary: 300s allowed, 301s rejected even if caller passes max_skew_seconds=999
    assert verify_provider_signature(provider, body, {hdr: sig, "X-Webhook-Timestamp": str(int(now - 300))}, secret=sec, now=now).valid
    stale = verify_provider_signature(provider, body, {hdr: sig, "X-Webhook-Timestamp": str(int(now - 301))}, secret=sec, max_skew_seconds=999, now=now)
    assert not stale.valid and "timestamp_outside_replay_window" in stale.reason
    with pytest.raises(ValueError, match="Unsupported webhook provider"):
        verify_provider_signature("slack", body, {}, secret="x", now=now)


@pytest.mark.asyncio
async def test_dedup_redis_and_inmemory_fallback() -> None:
    mem = InMemoryDedupStore()
    assert await mem.claim("github", "del-1", ttl_seconds=60) and not await mem.claim("github", "del-1", ttl_seconds=60)
    assert await mem.claim("gmail", "del-1", ttl_seconds=60) and await mem.exists("github", "del-1")
    fake_redis = _FakeAsyncRedis()
    store = WebhookDedupStore(redis_client=fake_redis, default_ttl_seconds=120)
    assert store.backend == "redis" and await store.claim("github", "del-99") and not await store.claim("github", "del-99")
    assert fake_redis.store[build_dedup_key("github", "del-99")] == ("1", 120)
    fallback = WebhookDedupStore(redis_client=_FakeAsyncRedis(fail=True), default_ttl_seconds=60)
    assert await fallback.claim("whatsapp", "wa-1") and not await fallback.claim("whatsapp", "wa-1")


def test_service_endpoints_dedup_and_dlq_replay() -> None:
    client, bus, dlq = _make_svc()
    h = client.get("/health")
    assert h.status_code == 200 and h.json()["port"] == 8010 and set(h.json()["supported_providers"]) == set(SECRETS)
    assert client.post("/webhooks/unknown", content=b"{}").status_code == 404
    body, now = json.dumps({"action": "opened"}).encode(), str(int(time.time()))
    bad = client.post("/webhooks/github", content=body, headers={"X-Hub-Signature-256": "sha256=bad", "X-Webhook-Timestamp": now})
    assert bad.status_code == 401 and bus.published_events[-1][0] == TOPIC_WEBHOOK_REJECTED
    hdrs = {"Content-Type": "application/json", "X-GitHub-Event": "pull_request", "X-GitHub-Delivery": "gh-1",
            "X-Hub-Signature-256": compute_hmac_signature(body, SECRETS["github"]), "X-Webhook-Timestamp": now}
    first = client.post("/webhooks/github", content=body, headers=hdrs)
    assert first.status_code == 200 and first.json()["status"] == "accepted"
    assert first.json()["envelope"]["untrusted_payload"].startswith('<untrusted_data source="webhook_github">')
    assert any(t == TOPIC_WEBHOOK_RECEIVED for t, _ in bus.published_events)
    dup = client.post("/webhooks/github", content=body, headers=hdrs)
    assert dup.status_code == 200 and dup.json()["status"] == "duplicate" and dup.json()["deduplicated"]
    dlq.record_dlq_event(DLQEventRecord(event_id="dlq-1", original_topic=TOPIC_WEBHOOK_RECEIVED, provider="github", error="timeout"))
    listed = client.get("/api/v1/webhooks/dlq?provider=github")
    assert listed.status_code == 200 and listed.json()["count"] == 1
    assert client.post("/api/v1/webhooks/dlq/dlq-1/replay", json={}, headers={"X-User-Role": "developer"}).status_code == 403
    assert client.post("/api/v1/webhooks/dlq/missing/replay", json={}, headers={"X-User-Role": "admin"}).status_code == 404
    assert client.post("/api/v1/webhooks/dlq/dlq-1/replay", json={"dry_run": True}, headers={"X-User-Role": "admin"}).json()["status"] == "dry_run"
    rep = client.post("/api/v1/webhooks/dlq/dlq-1/replay", json={"reason": "recovered"}, headers={"X-User-Role": "admin"})
    assert rep.status_code == 200 and rep.json()["status"] == "replayed"
    assert any(t == TOPIC_WEBHOOK_DLQ_REPLAYED for t, _ in bus.published_events)
    assert client.post("/api/v1/webhooks/dlq/dlq-1/replay", json={}, headers={"X-User-Role": "admin"}).status_code == 409


def test_api_gateway_proxy_routing_preserves_legacy(monkeypatch: pytest.MonkeyPatch) -> None:
    proxied: list[str] = []

    async def fake_post(self, url: str, **kwargs: Any) -> httpx.Response:
        proxied.append(url)
        return httpx.Response(200, json={"status": "proxied"}, headers={"content-type": "application/json"})

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    monkeypatch.setattr(gateway_main.settings, "auth_required", True)
    monkeypatch.setattr(gateway_main.settings, "webhook_proxy_enabled", False)
    with TestClient(gateway_main.app) as client:
        assert client.post("/api/v1/webhooks/whatsapp", json={"object": "wa"}).status_code == 200
        assert client.post("/api/v1/webhooks/ingest/github", json={"action": "ping"}).status_code == 200
        assert client.post("/api/v1/webhooks/ingest/bogus", json={}).status_code == 404
        assert all(":8010/webhooks/" in u for u in proxied) and len(proxied) == 2
        assert gateway_main._resolve_upstream("/api/v1/webhooks/dlq") == gateway_main.settings.webhook_ingestion_service_url.rstrip("/")
        assert client.get("/api/v1/webhooks/dlq").status_code == 401
        monkeypatch.setattr(gateway_main.settings, "webhook_proxy_enabled", True)
        assert client.post("/api/v1/webhooks/github", json={"action": "ping"}).json()["status"] == "proxied"


@pytest.mark.asyncio
async def test_mcp_36_tools_rbac_and_hitl_high_policy(monkeypatch: pytest.MonkeyPatch) -> None:
    assert len(TOOL_REGISTRY) == 65
    assert check_tool_role_permission("viewer", "webhook_dlq_list") and check_mcp_tool_permission("viewer", "webhook_dlq_list")
    for role in ("viewer", "developer"):
        assert not check_tool_role_permission(role, "webhook_dlq_replay") and not check_mcp_tool_permission(role, "webhook_dlq_replay")
    assert check_tool_role_permission("admin", "webhook_dlq_replay")
    ok, reason = check_tool_rbac("admin", "webhook_dlq_replay", trigger_source="webhook", hitl_approved=False)
    assert not ok and "webhook_requires_hitl" in reason

    mcp_client = InMemoryWebhookIngestionClient()
    assert (await webhook_dlq_list(client=mcp_client))["count"] == 1
    with pytest.raises(PermissionError):
        await webhook_dlq_replay("dlq-sample-001", caller_role="developer", client=mcp_client)
    with pytest.raises(ValueError):
        await webhook_dlq_replay("../bad", caller_role="admin", client=mcp_client)
    assert (await webhook_dlq_replay("dlq-sample-001", dry_run=True, caller_role="admin", client=mcp_client))["status"] == "dry_run"
    assert (await webhook_dlq_replay("dlq-sample-001", dry_run=False, caller_role="admin", client=mcp_client))["status"] == "replayed"
    assert (await mcp_client.replay_dlq("dlq-sample-001", DLQReplayRequest(), caller_role="admin"))["status"] == "already_replayed"

    monkeypatch.setattr("services.hitl_service.handlers_phase19._call_live_webhook_ingestion", lambda *a, **kw: None)
    policy_engine.reload()
    ev = policy_engine.evaluate("webhook_dlq_replay", auto_approve=True)
    assert ev.risk_level is RiskLevel.HIGH and ev.ttl_seconds == 900 and not ev.auto_approve_allowed and ev.block_reason
    assert "webhook_dlq_replay" in WRITE_HANDLERS and build_dry_run_preview("webhook_dlq_replay", {"event_id": "dlq-1"})["kind"] == "phase19_webhook"
    with pytest.raises(HTTPException) as exc:
        execute_webhook_dlq_replay({"event_id": "dlq-1", "role": "developer"})
    assert exc.value.status_code == 403
    EXECUTED_PHASE19_ACTIONS.clear()
    res = execute_webhook_dlq_replay({"event_id": "dlq-1", "role": "admin"})
    assert res["mode"] == "dry_run" and res["risk_level"] == "HIGH" and not res["executed"]
