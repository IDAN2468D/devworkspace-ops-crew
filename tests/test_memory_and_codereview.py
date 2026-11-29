from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from services.hitl_service import db as hitl_db
from services.hitl_service import handlers as hitl_handlers
from services.hitl_service import main as hitl_main
from services.ops_agent_service import agents as ops_agents
from services.ops_agent_service import main as ops_main
from services.ops_agent_service import tools as ops_tools
from services.ops_agent_service.mcp_connectors import MCPToolBundle
from services.ops_agent_service.memory import ConversationMemoryStore
from shared.events import TOPIC_HITL_ACTION_DECIDED
from shared.schemas import DomainEvent


class FakeSupervisor:
    def __init__(self, reply: str = "סיכום בוקר מוכן") -> None:
        self.reply = reply
        self.received_prompts: list[str] = []

    async def arun(self, prompt: str) -> Any:
        self.received_prompts.append(prompt)
        return SimpleNamespace(content=self.reply)


@pytest.fixture()
def isolated_ops_client(monkeypatch: pytest.MonkeyPatch):
    store = ConversationMemoryStore(enabled=False)
    fake_supervisor = FakeSupervisor()
    monkeypatch.setattr(ops_main, "memory_store", store)
    monkeypatch.setattr(ops_main, "build_ops_supervisor", lambda _bundle: fake_supervisor)

    async def _no_pending():
        return []

    monkeypatch.setattr(ops_main, "_fetch_pending_actions", _no_pending)
    ops_main.event_bus.published_events.clear()
    ops_main.event_bus._local_subscribers.clear()

    with TestClient(ops_main.app) as client:
        yield client, store, fake_supervisor


@pytest.fixture()
def isolated_hitl_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "hitl_codereview.db"
    engine = create_engine(
        f"sqlite:///{db_file}",
        future=True,
        connect_args={"check_same_thread": False},
    )
    SessionLocal = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )
    hitl_db.HITLBase.metadata.create_all(bind=engine)

    monkeypatch.setattr(hitl_db, "engine", engine)
    monkeypatch.setattr(hitl_db, "SessionLocal", SessionLocal)
    monkeypatch.setattr(hitl_main, "get_hitl_session", lambda: SessionLocal())
    hitl_main.event_bus.published_events.clear()
    hitl_main.event_bus._local_subscribers.clear()

    with TestClient(hitl_main.app) as client:
        yield client
    engine.dispose()


# ============================================================
# 1. Conversation Memory & Fallback Tests
# ============================================================


def test_memory_store_session_crud_and_limits():
    store = ConversationMemoryStore(enabled=False, max_turns_per_session=5)
    assert store.backend == "memory"

    for idx in range(7):
        store.append_turn("sess-1", "user", f"msg-{idx}")

    history = store.get_history("sess-1", limit=10)
    assert len(history) == 5
    assert [t["content"] for t in history] == ["msg-2", "msg-3", "msg-4", "msg-5", "msg-6"]

    recent_two = store.get_history("sess-1", limit=2)
    assert [t["content"] for t in recent_two] == ["msg-5", "msg-6"]

    assert store.clear_session("sess-1") is True
    assert store.get_history("sess-1") == []
    assert store.clear_session("sess-1") is False


def test_memory_store_falls_back_to_memory_when_redis_unavailable():
    store = ConversationMemoryStore(redis_url="redis://127.0.0.1:1/0", enabled=True)
    assert store.backend == "memory"

    store.append_turn("fallback-sess", "user", "hello")
    assert len(store.get_history("fallback-sess")) == 1


def test_build_context_block_combines_preferences_and_history():
    store = ConversationMemoryStore(enabled=False)
    assert store.build_context_block("empty") == ""

    store.record_hitl_decision(
        action_type="gmail_draft",
        status="rejected",
        summary="טיוטת מייל באנגלית",
        note="נא לכתוב תמיד בעברית קצרה",
    )
    store.append_turn("s1", "user", "מה המצב ב-GitHub?")
    store.append_turn("s1", "assistant", "יש PR #14 פתוח.")

    block = store.build_context_block("s1")
    assert "REJECTED" in block
    assert "gmail_draft" in block
    assert "נא לכתוב תמיד בעברית קצרה" in block
    assert "user: מה המצב ב-GitHub?" in block
    assert "assistant: יש PR #14 פתוח." in block


# ============================================================
# 2. Ops Agent Service Endpoints & Prompt Enrichment Tests
# ============================================================


def test_ops_run_enriches_prompt_and_persists_session_turns(isolated_ops_client):
    client, store, fake_supervisor = isolated_ops_client

    # Record a rejection preference first
    fb_resp = client.post(
        "/api/v1/ops/feedback",
        json={
            "action_type": "calendar_event_create",
            "status": "rejected",
            "summary": "פגישה בשעה 08:00",
            "note": "אל תקבע פגישות לפני 10:00",
        },
    )
    assert fb_resp.status_code == 200
    assert fb_resp.json()["recorded"] is True

    # First run on session "morning-1"
    r1 = client.post(
        "/api/v1/ops/run",
        json={"prompt": "בדוק מיילים חדשים", "session_id": "morning-1"},
    )
    assert r1.status_code == 200
    assert r1.json()["supervisor_output"] == "סיכום בוקר מוכן"
    assert "אל תקבע פגישות לפני 10:00" in fake_supervisor.received_prompts[0]
    assert "בדוק מיילים חדשים" in fake_supervisor.received_prompts[0]

    # Second run on same session should include turn 1 history
    r2 = client.post(
        "/api/v1/ops/run",
        json={"prompt": "ומה לגבי היומן?", "session_id": "morning-1"},
    )
    assert r2.status_code == 200
    second_prompt = fake_supervisor.received_prompts[1]
    assert "user: בדוק מיילים חדשים" in second_prompt
    assert "assistant: סיכום בוקר מוכן" in second_prompt
    assert "ומה לגבי היומן?" in second_prompt

    # Inspect session endpoint
    sess_resp = client.get("/api/v1/ops/sessions/morning-1")
    assert sess_resp.status_code == 200
    turns = sess_resp.json()["turns"]
    assert len(turns) == 4
    assert turns[0]["role"] == "user"
    assert turns[1]["role"] == "assistant"

    # Delete session endpoint
    del_resp = client.delete("/api/v1/ops/sessions/morning-1")
    assert del_resp.status_code == 200
    assert del_resp.json()["cleared"] is True
    assert client.get("/api/v1/ops/sessions/morning-1").json()["turns"] == []


def test_ops_run_uses_default_session_when_omitted(isolated_ops_client):
    client, _store, _fake_supervisor = isolated_ops_client

    resp = client.post("/api/v1/ops/run", json={"prompt": "בריף מהיר"})
    assert resp.status_code == 200

    default_sess = client.get("/api/v1/ops/sessions/default")
    assert default_sess.status_code == 200
    assert len(default_sess.json()["turns"]) == 2


def test_hitl_decision_learning_via_kafka_event_and_preferences_endpoint(isolated_ops_client):
    client, _store, _fake_supervisor = isolated_ops_client

    # Publish a hitl.action.decided event directly on ops_main.event_bus
    # (lifespan registered handle_hitl_decision_event as subscriber on TOPIC_HITL_ACTION_DECIDED)
    event = DomainEvent(
        event_type="hitl.action.decided",
        source_service="hitl-service",
        payload={
            "action_id": "act-99",
            "action_type": "github_pr_review",
            "status": "rejected",
            "summary": "פרסום ביקורת קוד על PR #14",
            "decision_note": "הוסף דוגמאות קוד להצעת התיקון",
        },
    )
    import asyncio

    asyncio.run(ops_main.handle_hitl_decision_event(TOPIC_HITL_ACTION_DECIDED, event))

    prefs_resp = client.get("/api/v1/ops/preferences")
    assert prefs_resp.status_code == 200
    prefs = prefs_resp.json()["preferences"]
    assert len(prefs) == 1
    assert prefs[0]["action_type"] == "github_pr_review"
    assert prefs[0]["status"] == "rejected"
    assert prefs[0]["note"] == "הוסף דוגמאות קוד להצעת התיקון"


# ============================================================
# 3. CodeReviewAgent & Tools Tests
# ============================================================


def test_code_review_agent_registered_in_ops_supervisor():
    team = ops_agents.build_ops_supervisor(MCPToolBundle())
    member_names = [m.name for m in team.members]
    assert "CodeReviewAgent" in member_names
    assert len(team.members) == 5

    cr_agent = next(m for m in team.members if m.name == "CodeReviewAgent")
    tool_names = [getattr(t, "__name__", str(t)) for t in (cr_agent.tools or [])]
    assert "get_github_pr_diff" in tool_names
    assert "search_hybrid_specs" in tool_names
    assert "search_project_specs_rag" in tool_names
    assert "request_github_pr_review" in tool_names


def test_get_github_pr_diff_mock_and_live(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(ops_tools.settings, "use_real_mcp", False)
    mock_diff = ops_tools.get_github_pr_diff("IDAN2468D/mcp-ai-ide-core", 14)
    assert "diff --git" in mock_diff
    assert "PR #14" in mock_diff
    assert "IDAN2468D/mcp-ai-ide-core" in mock_diff

    # Live GitHub API path
    captured: dict[str, Any] = {}

    def fake_get(url: str, headers: dict[str, str], timeout: float):
        captured["url"] = url
        captured["headers"] = headers
        return httpx.Response(
            200,
            text="diff --git a/app.py b/app.py\n+print('live')\n",
            request=httpx.Request("GET", url),
        )

    monkeypatch.setattr(ops_tools.settings, "use_real_mcp", True)
    monkeypatch.setattr(ops_tools.settings, "github_personal_access_token", "ghp_test_token")
    monkeypatch.setattr(ops_tools.httpx, "get", fake_get)

    live_diff = ops_tools.get_github_pr_diff("org/repo", 42)
    assert "print('live')" in live_diff
    assert captured["url"] == "https://api.github.com/repos/org/repo/pulls/42"
    assert captured["headers"]["Accept"] == "application/vnd.github.v3.diff"
    assert captured["headers"]["Authorization"] == "Bearer ghp_test_token"


def test_request_github_pr_review_enqueues_hitl_action(monkeypatch: pytest.MonkeyPatch):
    captured: dict[str, Any] = {}

    def fake_post(url: str, json: dict[str, Any], timeout: float):
        captured["url"] = url
        captured["json"] = json
        return httpx.Response(
            200,
            json={"action_id": "rev-123"},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(ops_tools.httpx, "post", fake_post)

    result = ops_tools.request_github_pr_review(
        repo="IDAN2468D/mcp-ai-ide-core",
        pr_number=14,
        event="request_changes",
        body="אסור לעקוף את HITL עבור gmail_draft.",
    )
    assert "rev-123" in result
    assert captured["url"].endswith("/api/v1/hitl/enqueue")
    assert captured["json"]["agent_name"] == "CodeReviewAgent"
    assert captured["json"]["action_type"] == "github_pr_review"
    assert captured["json"]["payload"] == {
        "repo": "IDAN2468D/mcp-ai-ide-core",
        "pr_number": 14,
        "event": "REQUEST_CHANGES",
        "body": "אסור לעקוף את HITL עבור gmail_draft.",
    }


# ============================================================
# 4. HITL Handler for github_pr_review (Dry-Run & Live + E2E)
# ============================================================


def test_hitl_github_pr_review_handler_dry_run_and_live(monkeypatch: pytest.MonkeyPatch):
    assert "github_pr_review" in hitl_handlers.WRITE_HANDLERS
    assert "github_pr_review" in hitl_handlers.ACTION_HANDLERS

    payload = {
        "repo": "IDAN2468D/mcp-ai-ide-core",
        "pr_number": 14,
        "event": "REQUEST_CHANGES",
        "body": "Please enforce HITL gate unconditionally.",
    }

    monkeypatch.setattr(hitl_handlers.settings, "use_real_mcp", False)
    dry = hitl_handlers._execute_github_pr_review(payload)
    assert dry["mode"] == "dry_run"
    assert dry["submitted_review"] is True
    assert dry["pr_number"] == 14
    assert dry["event"] == "REQUEST_CHANGES"

    captured: dict[str, Any] = {}

    def fake_post(url: str, headers: dict[str, str], json: dict[str, Any], timeout: float):
        captured["url"] = url
        captured["headers"] = headers
        captured["json"] = json
        return httpx.Response(
            200,
            json={"id": 9876, "html_url": "https://github.com/IDAN2468D/mcp-ai-ide-core/pull/14#review-9876"},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(hitl_handlers.settings, "use_real_mcp", True)
    monkeypatch.setattr(hitl_handlers.settings, "github_personal_access_token", "ghp_live_token")
    monkeypatch.setattr(hitl_handlers.httpx, "post", fake_post)

    live = hitl_handlers._execute_github_pr_review(payload)
    assert live["mode"] == "live"
    assert live["submitted_review"] is True
    assert live["review_id"] == 9876
    assert captured["url"] == "https://api.github.com/repos/IDAN2468D/mcp-ai-ide-core/pulls/14/reviews"
    assert captured["json"] == {
        "event": "REQUEST_CHANGES",
        "body": "Please enforce HITL gate unconditionally.",
    }


def test_hitl_service_executes_github_pr_review_and_streams_to_ops_memory(
    isolated_hitl_client: TestClient,
    isolated_ops_client,
):
    ops_client, _store, _fake_supervisor = isolated_ops_client

    # Wire hitl-service local Kafka event bus -> ops-agent-service learning handler
    hitl_main.event_bus.subscribe_local(
        [TOPIC_HITL_ACTION_DECIDED],
        ops_main.handle_hitl_decision_event,
    )

    enq = isolated_hitl_client.post(
        "/api/v1/hitl/enqueue",
        json={
            "agent_name": "CodeReviewAgent",
            "action_type": "github_pr_review",
            "summary": "ביקורת קוד ל-PR #14",
            "payload": {
                "repo": "IDAN2468D/mcp-ai-ide-core",
                "pr_number": 14,
                "event": "COMMENT",
                "body": "Looks good overall, minor naming tweak.",
            },
        },
    )
    assert enq.status_code == 200
    action_id = enq.json()["action_id"]

    decided = isolated_hitl_client.post(
        f"/api/v1/hitl/{action_id}/decide",
        json={"approve": True, "note": "ביקורת מדויקת ומועילה"},
    )
    assert decided.status_code == 200
    body = decided.json()
    assert body["status"] == "executed"
    assert body["execution_result"]["submitted_review"] is True
    assert body["execution_result"]["mode"] == "dry_run"

    # Verify ops-agent-service learned the decision via Kafka event
    prefs = ops_client.get("/api/v1/ops/preferences").json()["preferences"]
    assert len(prefs) == 1
    assert prefs[0]["action_type"] == "github_pr_review"
    assert prefs[0]["status"] == "executed"
    assert prefs[0]["note"] == "ביקורת מדויקת ומועילה"


def test_model_pinning_and_429_rate_limit_graceful_recovery(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(ops_agents.settings, "gemini_model_id", "gemini-3.5-flash-lite")
    sup_model, workers = ops_agents._resolve_agent_model_ids()
    assert sup_model == "gemini-3.5-flash-lite"
    assert workers == ["gemini-3.5-flash-lite"]

    team = ops_agents.build_ops_supervisor(MCPToolBundle())
    assert team.model.id == "gemini-3.5-flash-lite"
    assert team.model.retries == 3
    assert all(m.model.id == "gemini-3.5-flash-lite" for m in team.members)

    fast_agent = ops_agents.build_fast_ops_agent(MCPToolBundle())
    assert fast_agent.name == "FastOpsAgent"
    assert fast_agent.model.id == "gemini-3.5-flash-lite"
    assert len(fast_agent.tools or []) >= 12

    # Memory store filters out any historical RESOURCE_EXHAUSTED error turn
    store = ConversationMemoryStore(enabled=False)
    store.append_turn("tg-1", "user", "בדוק מיילים")
    store.append_turn("tg-1", "assistant", '{"error": {"code": 429, "status": "RESOURCE_EXHAUSTED"}}')
    ctx = store.build_context_block("tg-1")
    assert "RESOURCE_EXHAUSTED" not in ctx
    assert "בדוק מיילים" in ctx

    # GitHub issue tool normalizes bare service name to owner/repo default
    captured_repo: dict[str, Any] = {}

    def fake_post(url: str, json: dict[str, Any], timeout: float):
        captured_repo["repo"] = json["payload"]["repo"]
        return httpx.Response(200, json={"action_id": "iss-1"}, request=httpx.Request("POST", url))

    monkeypatch.setattr(ops_tools.httpx, "post", fake_post)
    ops_tools.request_github_issue(repo="hitl-service", title="CI failed", body="Fix test")
    assert "/" in captured_repo["repo"]
