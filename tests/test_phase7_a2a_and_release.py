"""Phase 7 Step 7.4 test suite: A2A v1.0.1 Gateway, Release Gate E2E, Postman Folder 12 & Grafana Panels."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from services.api_gateway import main as gateway_main
from services.api_gateway.a2a_router import (
    reset_a2a_store,
    sign_agent_card_jws,
    update_a2a_task_status,
)
from services.hitl_service import handlers as hitl_handlers
from services.hitl_service.policy_engine import HITLPolicyEngine, RiskLevel
from services.ops_agent_service.agents_governance import ReleaseCaptainAgent
from services.scheduler_service.operator_jobs import dispatch_operator_job
from shared.auth_utils import create_jwt_token
from shared.events import TOPIC_A2A_TASK_UPDATED, KafkaEventBus


@pytest.fixture()
def a2a_client(monkeypatch: pytest.MonkeyPatch):
    reset_a2a_store()
    gateway_main.event_bus.published_events.clear()
    gateway_main.event_bus._local_subscribers.clear()
    monkeypatch.setattr(gateway_main.settings, "a2a_enabled", True)
    monkeypatch.setattr(gateway_main.settings, "auth_required", True)
    with TestClient(gateway_main.app) as client:
        yield client
    reset_a2a_store()


def _auth_header(role: str, tenant_id: str = "tenant-a") -> dict[str, str]:
    token = create_jwt_token(
        sub=f"user-{role}",
        secret_key=gateway_main.settings.jwt_secret_key,
        algorithm=gateway_main.settings.jwt_algorithm,
        role=role,
        tenant_id=tenant_id,
    )
    return {"Authorization": f"Bearer {token}"}


# ---------------------------------------------------------------------------
# 1. A2A Agent Card (`GET /.well-known/agent-card.json`)
# ---------------------------------------------------------------------------


def test_a2a_agent_card_public_and_valid_jws_signature(a2a_client: TestClient):
    # Accessible publicly even when auth_required=True
    resp = a2a_client.get("/.well-known/agent-card.json")
    assert resp.status_code == 200
    card = resp.json()
    assert card["protocol_version"] == "1.0.1"
    assert card["capabilities"]["streaming"] is True
    assert len(card["skills"]) >= 5
    assert card["jws_signature"]
    assert resp.headers.get("X-A2A-Signature") == card["jws_signature"]

    # Verify JWS signature matches canonical unsigned payload
    unsigned = {k: v for k, v in card.items() if k != "jws_signature"}
    expected_jws = sign_agent_card_jws(unsigned, str(gateway_main.settings.jwt_secret_key))
    assert card["jws_signature"] == expected_jws


# ---------------------------------------------------------------------------
# 2. A2A Tasks (`POST /api/v1/a2a/tasks` & `GET /api/v1/a2a/tasks/{task_id}`)
# ---------------------------------------------------------------------------


def test_a2a_tasks_rbac_hitl_mapping_sse_and_tenant_isolation(a2a_client: TestClient):
    # Viewer is forbidden from creating tasks (403)
    resp_viewer = a2a_client.post(
        "/api/v1/a2a/tasks",
        json={"prompt": "Run SRE check"},
        headers=_auth_header("viewer", "tenant-a"),
    )
    assert resp_viewer.status_code == 403

    # Developer creates a standard task -> completed + emits TOPIC_A2A_TASK_UPDATED
    resp_dev = a2a_client.post(
        "/api/v1/a2a/tasks",
        json={"prompt": "Check service graph health"},
        headers=_auth_header("developer", "tenant-a"),
    )
    assert resp_dev.status_code == 200
    task_ok = resp_dev.json()
    assert task_ok["status"] == "completed"
    assert task_ok["tenant_id"] == "tenant-a"
    assert len(task_ok["artifacts"]) >= 1
    assert any(t == TOPIC_A2A_TASK_UPDATED for t, _ in gateway_main.event_bus.published_events)

    # Admin creates a HITL-gated task -> maps to input-required with hitl_action_id
    resp_hitl = a2a_client.post(
        "/api/v1/a2a/tasks",
        json={"prompt": "Rollback ops-agent-service", "metadata": {"requires_hitl": True, "hitl_action_id": "act-77"}},
        headers=_auth_header("admin", "tenant-a"),
    )
    assert resp_hitl.status_code == 200
    hitl_task = resp_hitl.json()
    assert hitl_task["status"] == "input-required"
    assert hitl_task["hitl_action_id"] == "act-77"

    # Viewer in SAME tenant can read task status
    get_same = a2a_client.get(
        f"/api/v1/a2a/tasks/{hitl_task['task_id']}",
        headers=_auth_header("viewer", "tenant-a"),
    )
    assert get_same.status_code == 200
    assert get_same.json()["status"] == "input-required"
    assert get_same.json()["hitl_action_id"] == "act-77"

    # Auto-mapping pending HITL status back to input-required on GET
    update_a2a_task_status(hitl_task["task_id"], "working", hitl_action_id="act-77")
    get_remapped = a2a_client.get(
        f"/api/v1/a2a/tasks/{hitl_task['task_id']}",
        headers=_auth_header("developer", "tenant-a"),
    )
    assert get_remapped.status_code == 200
    assert get_remapped.json()["status"] == "input-required"

    # Different tenant is isolated (404)
    get_other = a2a_client.get(
        f"/api/v1/a2a/tasks/{hitl_task['task_id']}",
        headers=_auth_header("admin", "tenant-b"),
    )
    assert get_other.status_code == 404

    # SSE streaming mode
    resp_sse = a2a_client.post(
        "/api/v1/a2a/tasks?stream=true",
        json={"prompt": "Stream status transitions"},
        headers={**_auth_header("developer", "tenant-a"), "Accept": "text/event-stream"},
    )
    assert resp_sse.status_code == 200
    assert "text/event-stream" in resp_sse.headers.get("content-type", "")
    assert "event: task_status" in resp_sse.text
    assert '"status": "submitted"' in resp_sse.text
    assert '"status": "working"' in resp_sse.text
    assert '"status": "completed"' in resp_sse.text


# ---------------------------------------------------------------------------
# 3. End-to-End ReleaseCaptain Gate + HITL Policy + Post-Deploy Canary
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_release_captain_e2e_gate_hitl_and_post_deploy_canary(monkeypatch: pytest.MonkeyPatch):
    queued: list[dict[str, Any]] = []
    monkeypatch.setattr(
        "services.ops_agent_service.agents_governance._enqueue_hitl_safe",
        lambda agent, action, summary, payload: queued.append({"action": action, "payload": payload})
        or {"status": "pending_hitl", "action_type": action},
    )

    captain = ReleaseCaptainAgent()
    report = captain.evaluate_readiness(
        version="v7.0.0", evals_passed=True, tests_passed=True, open_high_hitl=0, dlq_count=0
    )
    assert report.ready is True
    assert len(queued) == 1
    assert queued[0]["action"] == "release_publish_tag"

    # HITL Policy enforces HIGH risk & no auto-approve for release_publish_tag
    policy = HITLPolicyEngine().evaluate("release_publish_tag", auto_approve=True)
    assert policy.risk_level == RiskLevel.HIGH
    assert policy.auto_approve_allowed is False

    # Offline execution handler succeeds after human approval
    exec_res = hitl_handlers.ACTION_HANDLERS["release_publish_tag"](queued[0]["payload"])
    assert exec_res["tag_published"] is True
    assert exec_res["version"] == "v7.0.0"

    # Post-deploy canary verification (healthy -> promote)
    bus = KafkaEventBus(service_name="release-e2e", enabled=False)
    canary = await dispatch_operator_job(
        "post_deploy_canary",
        payload={"service_name": "ops-agent-service", "version": "v7.0.0", "mock_error_rate": 0.005, "use_mock": True},
        event_bus=bus,
    )
    assert canary["canary_healthy"] is True
    assert canary["recommendation"] == "promote"


# ---------------------------------------------------------------------------
# 4. Postman Folder 12 & Grafana Phase 7 Dashboard Panels
# ---------------------------------------------------------------------------


def test_postman_collection_has_folder_12_and_grafana_has_phase7_panels():
    postman_dir = Path("postman/collections/devworkspace-ops-crew")
    assert postman_dir.exists()
    dir_folders = [p.name for p in postman_dir.iterdir() if p.is_dir() and not p.name.startswith(".")]
    assert len(dir_folders) >= 12
    assert "12 - סוכנים אוטונומיים ו-A2A (Phase 7)" in dir_folders

    postman_path = Path("postman/DevWorkspace_Ops_Crew_Microservices.postman_collection.json")
    assert postman_path.exists()
    postman_data = json.loads(postman_path.read_text(encoding="utf-8"))
    folders = postman_data.get("item") or []
    folder_names = [f.get("name", "") for f in folders]
    assert "12 - סוכנים אוטונומיים ו-A2A (Phase 7)" in folder_names
    folder_12 = next(f for f in folders if f.get("name") == "12 - סוכנים אוטונומיים ו-A2A (Phase 7)")
    assert len(folder_12.get("item") or []) >= 6

    grafana_path = Path("infra/grafana/provisioning/dashboards/ops_crew_overview.json")
    assert grafana_path.exists()
    raw_dashboard = grafana_path.read_text(encoding="utf-8")
    for metric in (
        "sre_incidents_diagnosed_total",
        "appsec_findings_falsified_total",
        "finops_cost_anomaly_usd",
        "learned_memory_hits_total",
        "durable_workflow_recoveries_total",
        "a2a_tasks_total",
    ):
        assert metric in raw_dashboard
