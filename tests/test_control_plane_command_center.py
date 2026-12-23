"""Unit tests for Feature #4: control-plane-live-command-center."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient

from services.api_gateway import command_center_router as cc_mod
from services.api_gateway.command_center_router import create_command_center_router
from shared.schemas_briefing_v2 import BriefingSection, ProactiveBriefingReport


def _make_settings() -> Any:
    return SimpleNamespace(
        hitl_service_url="http://hitl-service:8002",
        jwt_secret_key="test-secret-key",
        jwt_algorithm="HS256",
        pc_bridge_url="",
        pc_bridge_secret="",
        pc_bridge_enabled=False,
    )


def _make_client() -> TestClient:
    app = FastAPI()
    app.include_router(create_command_center_router(_make_settings()))
    return TestClient(app)


def test_command_center_status_graceful_offline_fallback(monkeypatch: Any) -> None:
    async def fake_hitl_offline(_url: str, timeout_s: float = 4.0) -> dict[str, Any]:
        return {"online": False, "count": 0, "items": [], "error_type": "ConnectError"}

    monkeypatch.setattr(cc_mod, "_fetch_pending_hitl", fake_hitl_offline)
    client = _make_client()
    resp = client.get("/api/v1/control-plane/status")
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert body["read_only"] is True
    assert body["hitl"]["online"] is False
    assert body["pc_bridge"]["online"] is False
    assert isinstance(body["macros"], list)
    assert len(body["macros"]) >= 5


def test_command_center_briefing_read_only(monkeypatch: Any) -> None:
    async def fake_briefing(*, mode: str = "morning", city: str = "Rishon LeZion") -> ProactiveBriefingReport:
        return ProactiveBriefingReport(
            ok=True,
            mode=mode,  # type: ignore[arg-type]
            city=city,
            read_only=True,
            degraded_sources=[],
            sections=[
                BriefingSection(
                    source="weather",
                    title_he="מזג אוויר",
                    summary_he="24°C בהיר",
                    status="ok",
                    read_only=True,
                    data={},
                )
            ],
            voice_script_he="בוקר טוב",
        )

    monkeypatch.setattr(cc_mod, "build_proactive_briefing", fake_briefing)
    client = _make_client()
    resp = client.post("/api/v1/control-plane/briefing", json={"mode": "morning", "city": "Rishon LeZion"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is True
    assert data["read_only"] is True
    assert data["mode"] == "morning"
    assert data["sections"][0]["source"] == "weather"


def test_command_center_hitl_decide_rbac_enforced() -> None:
    client = _make_client()
    unauth = client.post("/api/v1/control-plane/hitl/act-1/decide", json={"approve": True})
    assert unauth.status_code == 401

    viewer = client.post(
        "/api/v1/control-plane/hitl/act-1/decide",
        headers={"X-User-Role": "viewer"},
        json={"approve": True},
    )
    assert viewer.status_code == 403


def test_command_center_js_has_no_raw_inner_html() -> None:
    js_path = Path("web/control-plane/command_center.js")
    assert js_path.exists()
    text = js_path.read_text(encoding="utf-8")
    assert "innerHTML" not in text
    assert "outerHTML" not in text
    assert "document.write" not in text
    assert "PC_BRIDGE_SECRET" not in text
