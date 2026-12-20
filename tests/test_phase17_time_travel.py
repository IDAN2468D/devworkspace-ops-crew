"""Phase 17 Track 2 tests: AG-UI Time-Travel Debugger, Fork-and-Replay SSE, RBAC, and Control Plane UI."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from services.api_gateway import ag_ui_timetravel
from services.api_gateway.lifespan import GatewaySettings
from services.audit_service import main as audit_main
from services.audit_service.mongo_store import InMemoryAuditStore
from shared.auth_utils import create_jwt_token
from shared.events import TOPIC_HITL_ACTION_REQUESTED
from shared.schemas import AgentRunTrace, AuditEventRecord

REPO_ROOT = Path(__file__).resolve().parent.parent
CONTROL_PLANE_DIR = REPO_ROOT / "web" / "control-plane"
JWT_SECRET = "phase17-timetravel-jwt-secret-key-32b"


def _parse_sse(raw_text: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for block in raw_text.strip().split("\n\n"):
        if not block.strip():
            continue
        name, payload = "", {}
        for line in block.splitlines():
            if line.startswith("event:"):
                name = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                payload = json.loads(line.split(":", 1)[1].strip())
        events.append((name, payload))
    return events


@pytest.fixture()
def seeded_store(monkeypatch: pytest.MonkeyPatch) -> InMemoryAuditStore:
    import asyncio

    mem = InMemoryAuditStore()
    base = datetime(2026, 12, 20, 8, 0, 0, tzinfo=UTC)
    asyncio.run(
        mem.insert_event(
            AuditEventRecord(
                event_id="evt-tt-1",
                topic=TOPIC_HITL_ACTION_REQUESTED,
                event_type=TOPIC_HITL_ACTION_REQUESTED,
                trace_id="trace-tt-1",
                tenant_id="tenant-a",
                source_service="hitl-service",
                payload={"model": "gemini-2.5-pro", "tool_name": "gmail_send", "status": "pending"},
                timestamp=base,
            )
        )
    )
    asyncio.run(
        mem.upsert_agent_run(
            AgentRunTrace(
                run_id="run-tt-1",
                trace_id="trace-tt-1",
                tenant_id="tenant-a",
                session_id="sess-1",
                agent_name="OpsSupervisor",
                prompt="Send daily ops summary",
                output="Sent summary email to ops team.",
                tool_calls=["gmail_send", "search_hybrid_specs"],
                cost_usd=0.02,
                latency_ms=800.0,
                status="completed",
                created_at=base + timedelta(seconds=5),
            )
        )
    )
    monkeypatch.setattr(audit_main, "store", mem)
    return mem


def test_audit_checkpoints_and_fork_dry_run_isolation(seeded_store: InMemoryAuditStore) -> None:
    with TestClient(audit_main.app) as client:
        cps_resp = client.get("/audit/traces/trace-tt-1/checkpoints", headers={"X-Tenant-ID": "tenant-a"})
        assert cps_resp.status_code == 200
        body = cps_resp.json()
        assert body["total_checkpoints"] == 2
        assert body["checkpoints"][0]["step_index"] == 0
        assert body["checkpoints"][1]["step_index"] == 1
        assert body["checkpoints"][1]["tool_calls"] == ["gmail_send", "search_hybrid_specs"]

        # Tenant B cannot read Tenant A checkpoints
        assert client.get("/audit/traces/trace-tt-1/checkpoints", headers={"X-Tenant-ID": "tenant-b"}).status_code == 404

        # Out-of-range checkpoint returns 400
        bad = client.post("/audit/traces/trace-tt-1/fork", headers={"X-Tenant-ID": "tenant-a"}, json={"step_index": 9})
        assert bad.status_code == 400

        # Valid dry_run fork with model_override & state_patch
        fork_resp = client.post(
            "/audit/traces/trace-tt-1/fork",
            headers={"X-Tenant-ID": "tenant-a"},
            json={"step_index": 1, "model_override": "gemini-3.5-flash-lite", "state_patch": {"skip_write_tools": True}},
        )
        assert fork_resp.status_code == 200
        diff = fork_resp.json()
        assert diff["dry_run"] is True
        assert diff["original_model"] == "gemini-2.5-pro"
        assert diff["model_used"] == "gemini-3.5-flash-lite"
        assert diff["tool_calls_removed"] == ["gmail_send"]
        assert diff["token_delta"] < 0
        assert "--- original_output" in diff["unified_diff"]
        assert "model" in diff["state_delta"]
        # Original audit record must remain unmutated
        assert seeded_store.agent_runs["run-tt-1"].output == "Sent summary email to ops team."


def test_ag_ui_fork_sse_stream_and_rbac(seeded_store: InMemoryAuditStore, monkeypatch: pytest.MonkeyPatch) -> None:
    real_async_client = httpx.AsyncClient
    transport = httpx.ASGITransport(app=audit_main.app)

    def _routed_client(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        kwargs.setdefault("transport", transport)
        return real_async_client(*args, **kwargs)

    monkeypatch.setattr(ag_ui_timetravel.httpx, "AsyncClient", _routed_client)
    gw_settings = GatewaySettings(jwt_secret_key=JWT_SECRET, jwt_algorithm="HS256", audit_service_url="http://audit-service:8009")
    app = FastAPI()
    app.include_router(ag_ui_timetravel.create_ag_ui_timetravel_router(gw_settings))

    viewer_tok = create_jwt_token("u-v", JWT_SECRET, algorithm="HS256", role="viewer", tenant_id="tenant-a")
    dev_tok = create_jwt_token("u-d", JWT_SECRET, algorithm="HS256", role="developer", tenant_id="tenant-a")
    other_tok = create_jwt_token("u-o", JWT_SECRET, algorithm="HS256", role="admin", tenant_id="tenant-b")
    payload = {"trace_id": "trace-tt-1", "step_index": 1, "model_override": "gemini-2.5-flash", "state_patch": {"skip_write_tools": True}}

    with TestClient(app) as client:
        # Anonymous rejected with 401
        assert client.post("/api/v1/ag-ui/fork", json=payload).status_code == 401
        # Viewer forbidden with 403
        assert client.post("/api/v1/ag-ui/fork", json=payload, headers={"Authorization": f"Bearer {viewer_tok}"}).status_code == 403
        # Cross-tenant admin gets 404 (cannot spoof X-Tenant-ID)
        cross = client.post("/api/v1/ag-ui/fork", json=payload, headers={"Authorization": f"Bearer {other_tok}", "X-Tenant-ID": "tenant-a"})
        assert cross.status_code == 404

        # Developer gets full AG-UI SSE event stream
        ok = client.post("/api/v1/ag-ui/fork", json=payload, headers={"Authorization": f"Bearer {dev_tok}"})
        assert ok.status_code == 200 and ok.headers["content-type"].startswith("text/event-stream")
        events = _parse_sse(ok.text)
        assert [name for name, _ in events] == ["RUN_STARTED", "STATE_DELTA", "A2UI_SURFACE_UPDATE", "RUN_FINISHED"]
        delta_evt = dict(events)["STATE_DELTA"]
        assert any(op["path"] == "/model" for op in delta_evt["delta"])
        surface_evt = dict(events)["A2UI_SURFACE_UPDATE"]
        assert surface_evt["surface"]["kind"] == "audit_replay_diff"
        assert dict(events)["RUN_FINISHED"]["dry_run"] is True


def test_control_plane_includes_timetravel_panel_and_preserves_rtl() -> None:
    html = (CONTROL_PLANE_DIR / "index.html").read_text(encoding="utf-8")
    css = (CONTROL_PLANE_DIR / "styles.css").read_text(encoding="utf-8")
    js = (CONTROL_PLANE_DIR / "app.js").read_text(encoding="utf-8")
    assert 'dir="rtl"' in html and 'lang="he"' in html
    assert "Time-Travel" in html and "forkForm" in html
    assert ".tt-diff-grid" in css and ".cp-pill" in css
    assert "/api/v1/ag-ui/fork" in js and "/checkpoints" in js
