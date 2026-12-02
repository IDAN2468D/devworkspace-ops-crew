from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from services.hitl_service import db as hitl_db
from services.hitl_service import main as hitl_main
from services.hitl_service.policy_engine import HITLPolicyEngine, RiskLevel


@pytest.fixture()
def hitl_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "hitl_v2.db"
    engine = create_engine(f"sqlite:///{db_file}", future=True, connect_args={"check_same_thread": False})
    session_local = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    hitl_db.init_hitl_db(engine)

    monkeypatch.setattr(hitl_db, "engine", engine)
    monkeypatch.setattr(hitl_db, "SessionLocal", session_local)
    monkeypatch.setattr(hitl_main, "get_hitl_session", lambda: session_local())
    hitl_main.event_bus.published_events.clear()
    hitl_main.event_bus._local_subscribers.clear()

    with TestClient(hitl_main.app) as client:
        yield client, session_local
    engine.dispose()


def test_policy_engine_blocks_high_risk_auto_approve(tmp_path: Path, hitl_client):
    client, _ = hitl_client
    bad_yaml = tmp_path / "override.yaml"
    bad_yaml.write_text("actions:\n  gmail_send:\n    risk_level: HIGH\n    allow_auto_approve: true\n", encoding="utf-8")
    engine = HITLPolicyEngine(bad_yaml)
    decision = engine.evaluate("gmail_send", auto_approve=True)
    assert decision.risk_level == RiskLevel.HIGH
    assert decision.auto_approve_allowed is False
    assert decision.block_reason is not None

    resp = client.post(
        "/api/v1/hitl/actions",
        json={"agent_name": "GmailAgent", "action_type": "gmail_send", "summary": "Send", "payload": {"to": "a@b.com", "subject": "Hi", "body": "Test"}, "auto_approve": True},
    )
    assert resp.status_code == 403

    low_resp = client.post(
        "/api/v1/hitl/actions",
        json={"agent_name": "GmailAgent", "action_type": "gmail_draft", "summary": "Draft", "payload": {"to": "a@b.com", "subject": "Hi", "body": "Test"}, "auto_approve": True},
    )
    assert low_resp.status_code == 200
    assert low_resp.json()["risk_level"] == "LOW"
    assert low_resp.json()["status"] == "executed"


def test_patch_edit_pending_payload_before_approval(hitl_client):
    client, _ = hitl_client
    created = client.post(
        "/api/v1/hitl/actions",
        json={"agent_name": "GmailAgent", "action_type": "gmail_draft", "summary": "Orig", "payload": {"to": "old@example.com", "subject": "Old", "body": "Body"}},
    ).json()
    action_id = created["action_id"]

    patched = client.patch(
        f"/api/v1/hitl/{action_id}",
        json={"payload": {"to": "new@example.com", "subject": "Updated", "body": "Revised"}, "summary": "Updated summary", "reason": "Fixed recipient"},
    )
    assert patched.status_code == 200
    assert patched.json()["payload"]["to"] == "new@example.com"
    assert patched.json()["decision_note"] == "Fixed recipient"

    decided = client.post(f"/api/v1/hitl/{action_id}/decide", json={"approve": True, "note": "OK"})
    assert decided.status_code == 200
    assert decided.json()["execution_result"]["to"] == "new@example.com"

    post_edit = client.patch(f"/api/v1/hitl/{action_id}", json={"reason": "Too late"})
    assert post_edit.status_code == 409


def test_idempotency_key_deduplicates_enqueue_and_decide(hitl_client, monkeypatch: pytest.MonkeyPatch):
    client, _ = hitl_client
    calls = 0

    def counting_handler(payload: dict) -> dict:
        nonlocal calls
        calls += 1
        return {"mode": "dry_run", "created_draft": True, "to": payload["to"]}

    monkeypatch.setitem(hitl_main.WRITE_HANDLERS, "gmail_draft", counting_handler)
    body = {
        "agent_name": "GmailAgent",
        "action_type": "gmail_draft",
        "summary": "Idempotent draft",
        "payload": {"to": "idem@example.com", "subject": "S", "body": "B"},
    }
    first = client.post("/api/v1/hitl/actions", json=body, headers={"Idempotency-Key": "enq-123"})
    second = client.post("/api/v1/hitl/actions", json=body, headers={"Idempotency-Key": "enq-123"})
    assert first.status_code == 200 and second.status_code == 200
    assert first.json()["action_id"] == second.json()["action_id"]

    action_id = first.json()["action_id"]
    d1 = client.post(f"/api/v1/hitl/{action_id}/decide", json={"approve": True}, headers={"Idempotency-Key": "dec-1"})
    d2 = client.post(f"/api/v1/hitl/{action_id}/decide", json={"approve": True}, headers={"Idempotency-Key": "dec-1"})
    assert d1.status_code == 200 and d2.status_code == 200
    assert calls == 1


def test_ttl_expiration_marks_expired_publishes_event_and_metric(hitl_client):
    client, session_local = hitl_client
    action_id = client.post(
        "/api/v1/hitl/actions",
        json={
            "agent_name": "GitHubAgent",
            "action_type": "github_issue",
            "summary": "Stale issue",
            "payload": {"repo": "org/repo", "title": "T", "body": "B"},
        },
    ).json()["action_id"]

    with session_local() as session:
        rec = session.get(hitl_db.PendingActionModel, action_id)
        rec.expires_at = datetime.now(UTC) - timedelta(seconds=5)
        session.commit()

    assert client.get("/api/v1/hitl/pending").json() == []
    assert client.get(f"/api/v1/hitl/{action_id}").json()["status"] == "expired"
    assert client.post(f"/api/v1/hitl/{action_id}/decide", json={"approve": True}).status_code == 409

    topics = [topic for topic, _ in hitl_main.event_bus.published_events]
    assert "hitl.action.expired" in topics
    assert "hitl_actions_expired_total" in client.get("/metrics").text


def test_undo_compensating_rollback_and_metrics(hitl_client):
    client, _ = hitl_client
    for action_type, payload, expected_comp in [
        ("gmail_draft", {"to": "u@x.com", "subject": "S", "body": "B"}, "delete_draft"),
        (
            "calendar_event_create",
            {"summary": "Sync", "start_iso": "2026-01-01T10:00:00Z", "end_iso": "2026-01-01T11:00:00Z"},
            "cancel_event",
        ),
    ]:
        enq = client.post(
            "/api/v1/hitl/actions",
            json={"agent_name": "Ops", "action_type": action_type, "summary": "S", "payload": payload},
        ).json()
        aid = enq["action_id"]
        assert client.post(f"/api/v1/hitl/{aid}/decide", json={"approve": True}).status_code == 200
        undone = client.post(f"/api/v1/hitl/{aid}/undo", json={"reason": "Mistake"})
        assert undone.status_code == 200
        data = undone.json()
        assert data["status"] == "undone"
        assert data["undone_at"] is not None
        assert data["execution_result"]["rollback"]["compensating_action"] == expected_comp

    # Unsupported undo (gmail_send) returns 400
    send_id = client.post(
        "/api/v1/hitl/actions",
        json={"agent_name": "Ops", "action_type": "gmail_send", "summary": "Send", "payload": {"to": "a@b.com", "subject": "S", "body": "B"}},
    ).json()["action_id"]
    assert client.post(f"/api/v1/hitl/{send_id}/decide", json={"approve": True}).status_code == 200
    assert client.post(f"/api/v1/hitl/{send_id}/undo").status_code == 400

    topics = [topic for topic, _ in hitl_main.event_bus.published_events]
    assert "hitl.action.undone" in topics
    assert "hitl_actions_undone_total" in client.get("/metrics").text


def test_tenant_isolation_and_legacy_db_migration(tmp_path: Path, hitl_client):
    client, _ = hitl_client
    a_id = client.post(
        "/api/v1/hitl/actions",
        headers={"X-Tenant-ID": "tenant-alpha"},
        json={"agent_name": "Ops", "action_type": "gmail_draft", "summary": "Alpha", "payload": {"to": "a@a.com", "subject": "S", "body": "B"}},
    ).json()["action_id"]

    assert len(client.get("/api/v1/hitl/pending", headers={"X-Tenant-ID": "tenant-alpha"}).json()) == 1
    assert client.get("/api/v1/hitl/pending", headers={"X-Tenant-ID": "tenant-beta"}).json() == []
    assert client.get(f"/api/v1/hitl/{a_id}", headers={"X-Tenant-ID": "tenant-beta"}).status_code == 404
    assert client.post(f"/api/v1/hitl/{a_id}/decide", headers={"X-Tenant-ID": "tenant-beta"}, json={"approve": True}).status_code == 404

    legacy_engine = create_engine(f"sqlite:///{tmp_path / 'legacy.db'}", future=True)
    with legacy_engine.begin() as conn:
        conn.execute(text("CREATE TABLE pending_actions (action_id VARCHAR(36) PRIMARY KEY, agent_name VARCHAR(80) NOT NULL, action_type VARCHAR(64) NOT NULL, summary TEXT NOT NULL, payload JSON NOT NULL, status VARCHAR(24) NOT NULL)"))
    hitl_db.init_hitl_db(legacy_engine)
    cols = {c["name"] for c in hitl_db.inspect(legacy_engine).get_columns("pending_actions")}
    assert {"tenant_id", "risk_level", "idempotency_key", "expires_at", "undone_at"}.issubset(cols)
    legacy_engine.dispose()


def test_github_pr_review_falls_back_to_comment_on_422(monkeypatch: pytest.MonkeyPatch):
    import httpx

    from services.hitl_service import handlers as hitl_handlers

    calls: list[dict] = []

    def fake_post(url: str, headers: dict, json: dict, timeout: float) -> httpx.Response:
        calls.append({"url": url, "json": json})
        if json["event"] == "APPROVE":
            return httpx.Response(
                422,
                json={"message": "Unprocessable Entity", "errors": ["Can not approve your own pull request"]},
                request=httpx.Request("POST", url),
            )
        return httpx.Response(
            200,
            json={"id": 777, "html_url": "https://github.com/org/repo/pull/1#pullrequestreview-777"},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(hitl_handlers.settings, "use_real_mcp", True)
    monkeypatch.setattr(hitl_handlers.settings, "github_personal_access_token", "ghp_test")
    monkeypatch.setattr(hitl_handlers.httpx, "post", fake_post)

    result = hitl_handlers._execute_github_pr_review(
        {"repo": "org/repo", "pr_number": 1, "event": "APPROVE", "body": "LGTM!"}
    )
    assert len(calls) == 2
    assert calls[0]["json"]["event"] == "APPROVE"
    assert calls[1]["json"]["event"] == "COMMENT"
    assert result["mode"] == "live"
    assert result["event"] == "COMMENT"
    assert result["requested_event"] == "APPROVE"
    assert result["fallback_event"] == "COMMENT"
    assert result["review_id"] == 777
