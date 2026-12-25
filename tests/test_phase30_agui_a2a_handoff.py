"""Unit & API tests for Phase 30A: AG-UI <-> A2A Live Handoff & Editable HITL Resume (MCP #70)."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from services.api_gateway.a2a_router import reset_a2a_store
from services.api_gateway.ag_ui_a2a_bridge import reset_handoff_store
from services.api_gateway.main import app as gateway_app
from services.mcp_server_service.tools_agui_a2a_bridge import agui_a2a_handoff_bridge
from services.mcp_server_service.tools_registry import TOOL_REGISTRY, check_tool_role_permission


def _parse_sse_frames(body: str) -> list[tuple[str, dict]]:
    frames: list[tuple[str, dict]] = []
    for block in body.strip().split("\n\n"):
        event_name = ""
        data_line = ""
        for line in block.splitlines():
            if line.startswith("event: "):
                event_name = line[7:].strip()
            elif line.startswith("data: "):
                data_line = line[6:].strip()
        if event_name and data_line:
            frames.append((event_name, json.loads(data_line)))
    return frames


def test_phase30_registry_and_rbac_counts() -> None:
    assert len(TOOL_REGISTRY) == 84
    assert "agui_a2a_handoff_bridge" in TOOL_REGISTRY
    assert check_tool_role_permission("viewer", "agui_a2a_handoff_bridge", {"action": "inspect_handoffs"}) is True
    assert check_tool_role_permission("viewer", "agui_a2a_handoff_bridge", {"action": "propose_resume_draft"}) is False
    assert check_tool_role_permission("developer", "agui_a2a_handoff_bridge", {"action": "propose_resume_draft"}) is True


def test_agui_a2a_stream_emits_handoff_provenance_and_hitl_interrupt() -> None:
    reset_a2a_store()
    reset_handoff_store()
    client = TestClient(gateway_app)

    resp = client.post(
        "/api/v1/ag-ui/a2a/stream",
        headers={"X-User-Role": "developer", "X-Tenant-ID": "default"},
        json={
            "prompt": "Triage elevated 5xx rate on api-gateway",
            "source_agent": "OpsSupervisor",
            "target_agent": "IncidentSREAgent",
            "risk_level": "HIGH",
            "requires_hitl": True,
            "proposed_params": {"replicas": 2, "namespace": "prod"},
            "mcp_provenance": [
                {"tool_name": "query_prometheus_instant", "args_summary": {"query": "up"}, "read_only": True}
            ],
        },
    )
    assert resp.status_code == 200
    frames = _parse_sse_frames(resp.text)
    names = [name for name, _ in frames]
    assert names == [
        "RUN_STARTED",
        "A2A_HANDOFF",
        "MCP_PROVENANCE",
        "A2UI_SURFACE_UPDATE",
        "HITL_INTERRUPT",
        "RUN_FINISHED",
    ]
    interrupt_payload = dict(frames)["HITL_INTERRUPT"]
    assert interrupt_payload["status"] == "input-required"
    assert interrupt_payload["allow_auto_approve"] is False
    task_id = interrupt_payload["task_id"]

    # Unapproved resume must return 409
    r_unapproved = client.post(
        f"/api/v1/ag-ui/a2a/tasks/{task_id}/resume",
        headers={"X-User-Role": "developer", "X-Tenant-ID": "default"},
        json={"decision": "approve", "hitl_approved": False, "edited_params": {"replicas": 3}},
    )
    assert r_unapproved.status_code == 409
    assert r_unapproved.json()["detail"]["error_code"] == "HITL_APPROVAL_REQUIRED"

    # Viewer role must return 403
    r_viewer = client.post(
        f"/api/v1/ag-ui/a2a/tasks/{task_id}/resume",
        headers={"X-User-Role": "viewer", "X-Tenant-ID": "default"},
        json={"decision": "approve", "hitl_approved": True, "edited_params": {"replicas": 3}},
    )
    assert r_viewer.status_code == 403

    # Cross-tenant must return 404
    r_tenant = client.post(
        f"/api/v1/ag-ui/a2a/tasks/{task_id}/resume",
        headers={"X-User-Role": "developer", "X-Tenant-ID": "other-tenant"},
        json={"decision": "approve", "hitl_approved": True, "edited_params": {"replicas": 3}},
    )
    assert r_tenant.status_code == 404

    # Authorized developer resumes with edited params
    r_ok = client.post(
        f"/api/v1/ag-ui/a2a/tasks/{task_id}/resume",
        headers={"X-User-Role": "developer", "X-Tenant-ID": "default"},
        json={"decision": "approve", "hitl_approved": True, "edited_params": {"replicas": 4}, "note": "Scale up"},
    )
    assert r_ok.status_code == 200
    body = r_ok.json()
    assert body["status"] == "completed"
    assert body["resumed_task_id"] == task_id
    assert body["edited_params_applied"]["replicas"] == 4
    assert body["param_diff"]["replicas"] == {"before": 2, "after": 4}


def test_agui_a2a_stream_rejects_raw_html_xss() -> None:
    client = TestClient(gateway_app)
    resp = client.post(
        "/api/v1/ag-ui/a2a/stream",
        headers={"X-User-Role": "developer", "X-Tenant-ID": "default"},
        json={
            "prompt": "Check service",
            "source_agent": "OpsSupervisor",
            "target_agent": "<script>alert(1)</script>",
        },
    )
    assert resp.status_code == 422
    assert resp.json()["detail"]["error_code"] == "INVALID_SURFACE_PAYLOAD"


def test_mcp_tool_agui_a2a_handoff_bridge_contract() -> None:
    reset_handoff_store()
    sink: list[dict] = []

    emit_res = agui_a2a_handoff_bridge(
        action="emit_provenance",
        task_id="task-777",
        mcp_tool_used="query_tempo_traces",
        caller_role="developer",
        event_sink=sink,
    )
    assert emit_res["ok"] is True
    assert emit_res["event_topic"] == "agui.a2a.handoff.emitted"

    inspect_res = agui_a2a_handoff_bridge(action="inspect_handoffs", task_id="task-777", caller_role="viewer")
    assert inspect_res["ok"] is True
    assert inspect_res["read_only"] is True
    assert inspect_res["count"] == 1

    draft_res = agui_a2a_handoff_bridge(
        action="propose_resume_draft",
        task_id="task-777",
        edited_params={"replicas": 3},
        caller_role="developer",
        event_sink=sink,
    )
    assert draft_res["ok"] is True
    assert draft_res["hitl_required"] is True
    assert draft_res["executed"] is False
    assert draft_res["allow_auto_approve"] is False
    assert draft_res["approval_action"] == "a2a_interrupt_resume"

    bad_action = agui_a2a_handoff_bridge(action="force_complete", task_id="task-777", caller_role="admin")
    assert bad_action["ok"] is False
    assert bad_action["status_code"] == 400
    assert bad_action["error_code"] == "INVALID_ACTION"
