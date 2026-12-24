"""Tests for Phase 26 local-dev-env-doctor-and-autofix (MCP #63)."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from services.local_pc_bridge.config import PCBridgeSettings
from services.local_pc_bridge.dev_doctor_router import collect_doctor_report
from services.local_pc_bridge.main import create_app
from services.mcp_server_service.tools_dev_doctor import dev_env_doctor
from services.mcp_server_service.tools_registry import TOOL_REGISTRY
from services.notification_service.services.doctor_commands import handle_doctor_command
from shared.events_topics import TOPIC_DEV_DOCTOR_REPORTED


def _signed_get_headers(secret: str) -> dict[str, str]:
    ts = str(int(time.time()))
    sig = hmac.new(secret.encode("utf-8"), f"{ts}.".encode(), hashlib.sha256).hexdigest()
    return {"X-PC-Bridge-Timestamp": ts, "X-PC-Bridge-Signature": sig}


def test_env_parity_never_leaks_secret_values(tmp_path: Path) -> None:
    (tmp_path / ".env.example").write_text("JWT_SECRET_KEY=changeme\nNEW_FEATURE_FLAG=false\nEMPTY_VAR=\n", encoding="utf-8")
    (tmp_path / ".env").write_text("JWT_SECRET_KEY=super_secret_value_123\nEMPTY_VAR=\n", encoding="utf-8")

    report = collect_doctor_report(scope="env", repo_root=tmp_path)
    serialized = json.dumps(report.model_dump(mode="json"))
    assert "NEW_FEATURE_FLAG" in report.missing_keys
    assert "EMPTY_VAR" in report.empty_keys
    assert "super_secret_value_123" not in serialized
    assert report.overall_status == "fail"
    assert report.remediation_suggestions[0].requires_hitl is True
    assert report.remediation_suggestions[0].auto_executed is False


def test_ports_probe_and_hitl_remediation() -> None:
    report = collect_doctor_report(scope="ports", port_probe_fn=lambda p: p != 8787)
    by_name = {c.name: c for c in report.checks}
    assert by_name["pc_bridge_8787"].status == "fail"
    rem = by_name["pc_bridge_8787"].remediation_suggestion
    assert rem is not None
    assert rem.requires_hitl is True
    assert rem.auto_executed is False
    assert by_name["api_gateway_8000"].status == "pass"


def test_doctor_endpoint_and_mcp_tool_63(tmp_path: Path) -> None:
    assert "dev_env_doctor" in TOOL_REGISTRY
    events: list[dict] = []
    res = dev_env_doctor(scope="all", repo_root=str(tmp_path), event_bus=events)
    assert res["ok"] is True
    assert res["overall_status"] in ("pass", "warn", "fail")
    assert "checks" in res
    assert "remediation_suggestions" in res
    assert res["event_published"] is True
    assert events[0]["topic"] == TOPIC_DEV_DOCTOR_REPORTED

    bad = dev_env_doctor(scope="invalid")
    assert bad["ok"] is False
    assert bad["error_code"] == "INVALID_SCOPE"

    secret = "doctor-test-secret"
    client = TestClient(create_app(settings=PCBridgeSettings(pc_bridge_secret=secret)))
    resp = client.get("/pc/doctor/report", params={"scope": "ports"}, headers=_signed_get_headers(secret))
    assert resp.status_code == 200
    assert resp.json()["scope"] == "ports"


@pytest.mark.asyncio
async def test_telegram_doctor_command(tmp_path: Path) -> None:
    sent: list[str] = []

    async def _send(_cid: str, text: str, **_kw) -> None:
        sent.append(text)

    res = await handle_doctor_command("1", "env", repo_root=tmp_path, send_fn=_send)
    assert res["ok"] is True
    assert "Dev Env Doctor" in sent[-1]
