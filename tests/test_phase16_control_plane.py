"""Phase 16 Track 2 tests: AG-UI SSE router, A2UI surfaces, sanitizer, and web assets."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from services.api_gateway import ag_ui_router
from services.api_gateway.ag_ui_router import A2UIComponent, A2UISurface, sanitize_a2ui_surface

REPO_ROOT = Path(__file__).resolve().parent.parent
CONTROL_PLANE_DIR = REPO_ROOT / "web" / "control-plane"


def _build_client() -> TestClient:
    app = FastAPI()
    app.include_router(ag_ui_router.router)
    return TestClient(app)


def _parse_sse(raw_text: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for block in raw_text.strip().split("\n\n"):
        if not block.strip():
            continue
        event_name = ""
        data_payload: dict[str, Any] = {}
        for line in block.splitlines():
            if line.startswith("event:"):
                event_name = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                data_payload = json.loads(line.split(":", 1)[1].strip())
        events.append((event_name, data_payload))
    return events


def test_demo_surfaces_return_all_four_a2ui_kinds() -> None:
    client = _build_client()
    resp = client.get("/api/v1/ag-ui/surfaces/demo")
    assert resp.status_code == 200
    body = resp.json()
    assert body["protocol"] == "a2ui/1.0"
    surfaces = body["surfaces"]
    assert len(surfaces) == 4
    kinds = {s["kind"] for s in surfaces}
    assert kinds == {
        "hitl_v2_approval",
        "apev_dag_status",
        "kg_blast_radius",
        "audit_replay_diff",
    }
    for surface in surfaces:
        validated = sanitize_a2ui_surface(surface)
        assert validated.components
        assert "<script" not in json.dumps(surface).lower()


def test_ag_ui_stream_low_risk_event_order_without_hitl() -> None:
    client = _build_client()
    resp = client.post(
        "/api/v1/ag-ui/stream",
        json={
            "prompt": "Check APEV DAG pipeline status",
            "risk_level": "LOW",
            "surface_kind": "apev_dag_status",
        },
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")
    events = _parse_sse(resp.text)
    event_names = [name for name, _ in events]
    assert event_names == [
        "RUN_STARTED",
        "STATE_SNAPSHOT",
        "TOOL_CALL_START",
        "A2UI_SURFACE_UPDATE",
        "TEXT_MESSAGE_CONTENT",
        "RUN_FINISHED",
    ]
    assert events[-1][1]["status"] == "completed"
    surface_event = dict(events)["A2UI_SURFACE_UPDATE"]
    assert surface_event["surface"]["kind"] == "apev_dag_status"


@pytest.mark.parametrize("risk_level", ["HIGH", "CRITICAL"])
def test_ag_ui_stream_high_risk_emits_hitl_interrupt(risk_level: str) -> None:
    client = _build_client()
    resp = client.post(
        "/api/v1/ag-ui/stream",
        json={
            "prompt": "Restart api-gateway deployment",
            "risk_level": risk_level,
            "surface_kind": "hitl_v2_approval",
        },
    )
    assert resp.status_code == 200
    events = _parse_sse(resp.text)
    event_names = [name for name, _ in events]
    assert event_names == [
        "RUN_STARTED",
        "STATE_SNAPSHOT",
        "TOOL_CALL_START",
        "A2UI_SURFACE_UPDATE",
        "HITL_INTERRUPT",
        "TEXT_MESSAGE_CONTENT",
        "RUN_FINISHED",
    ]
    interrupt_payload = dict(events)["HITL_INTERRUPT"]
    assert interrupt_payload["requires_approval"] is True
    assert interrupt_payload["risk_level"] == risk_level
    assert events[-1][1]["status"] == "paused_for_hitl"


@pytest.mark.parametrize(
    "bad_value",
    [
        "<script>alert(1)</script>",
        "<img src=x onerror=alert(1)>",
        "<iframe src='https://evil.example'></iframe>",
        "javascript:alert(1)",
        "click onload=steal()",
    ],
)
def test_sanitize_a2ui_surface_rejects_html_and_xss(bad_value: str) -> None:
    malicious = A2UISurface(
        surface_id="surf-bad",
        kind="hitl_v2_approval",
        title="Approval Gate",
        components=[
            A2UIComponent(id="c-1", type="text", label="Details", value=bad_value),
        ],
    )
    with pytest.raises(ValueError, match="Raw HTML/script content rejected"):
        sanitize_a2ui_surface(malicious)


def test_sanitize_a2ui_surface_rejects_nested_metadata_html() -> None:
    malicious_dict = {
        "surface_id": "surf-meta",
        "kind": "kg_blast_radius",
        "title": "Blast Radius",
        "components": [
            {
                "id": "e-1",
                "type": "graph_edge",
                "label": "a -> b",
                "metadata": {"note": "<b>injected</b>"},
            }
        ],
    }
    with pytest.raises(ValueError, match="Raw HTML/script content rejected"):
        sanitize_a2ui_surface(malicious_dict)


def test_control_plane_web_assets_exist_and_are_configured() -> None:
    expected = ("index.html", "styles.css", "app.js", "nginx.conf", "Dockerfile")
    for filename in expected:
        asset = CONTROL_PLANE_DIR / filename
        assert asset.is_file(), f"Missing web/control-plane/{filename}"
        assert asset.stat().st_size > 0, f"Empty web/control-plane/{filename}"

    html = (CONTROL_PLANE_DIR / "index.html").read_text(encoding="utf-8")
    assert 'dir="rtl"' in html and 'lang="he"' in html

    js = (CONTROL_PLANE_DIR / "app.js").read_text(encoding="utf-8")
    assert "/api/v1/ag-ui/stream" in js
    assert "/api/v1/ag-ui/surfaces/demo" in js

    nginx = (CONTROL_PLANE_DIR / "nginx.conf").read_text(encoding="utf-8")
    assert "proxy_buffering off;" in nginx
    assert "/api/v1/ag-ui/" in nginx
