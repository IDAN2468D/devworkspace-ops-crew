"""Tests for pc-health-watchdog-alerts (thresholds, cooldown, transitions, no cmdline, MCP #59)."""

from __future__ import annotations

import pytest

from services.local_pc_bridge.health_watchdog_router import collect_sanitized_health_metrics
from services.mcp_server_service.tools_pc_watchdog import pc_health_watchdog
from services.mcp_server_service.tools_registry import TOOL_REGISTRY
from services.notification_service.services.pc_health_commands import handle_pchealth_command
from services.scheduler_service.pc_health_watchdog import PCHealthWatchdog
from shared.events_topics import ALL_TOPICS, TOPIC_PC_HEALTH_ALERT
from shared.rbac_matrix import _PHASE25_READ_ONLY_MCP_TOOLS
from shared.schemas_pc_watchdog import PCHealthSnapshot, ProcessSummary


def test_registry_and_topic_wired():
    assert "pc_health_watchdog" in TOOL_REGISTRY
    assert "pc_health_watchdog" in _PHASE25_READ_ONLY_MCP_TOOLS
    assert TOPIC_PC_HEALTH_ALERT in ALL_TOPICS


def test_high_ram_triggers_once_then_suppressed_by_cooldown():
    wd = PCHealthWatchdog()
    snap = PCHealthSnapshot(
        bridge_online=True,
        cpu_percent=35.0,
        ram_percent=94.0,
        disk_percent=50.0,
        top_processes=[ProcessSummary(pid=100, name="python", memory_percent=22.5)],
    )
    first = wd.evaluate(snap, bridge_online=True, now_ts=1000.0)
    assert any(a.alert_type == "high_ram" and not a.suppressed_by_cooldown for a in first.alerts)

    second = wd.evaluate(snap, bridge_online=True, now_ts=1060.0)
    assert second.suppressed_by_cooldown is True
    assert any(a.alert_type == "high_ram" and a.suppressed_by_cooldown for a in second.alerts)

    after_cd = wd.evaluate(snap, bridge_online=True, now_ts=1905.0)
    assert any(a.alert_type == "high_ram" and not a.suppressed_by_cooldown for a in after_cd.alerts)


def test_bridge_online_to_offline_transition_alert():
    wd = PCHealthWatchdog()
    snap = PCHealthSnapshot(bridge_online=True, cpu_percent=10.0, ram_percent=20.0, disk_percent=30.0)
    wd.evaluate(snap, bridge_online=True, now_ts=10.0)

    off = wd.evaluate(None, bridge_online=False, now_ts=20.0)
    assert any(a.alert_type == "bridge_offline" for a in off.alerts)

    still_off = wd.evaluate(None, bridge_online=False, now_ts=30.0)
    assert not any(a.alert_type == "bridge_offline" for a in still_off.alerts)

    back = wd.evaluate(snap, bridge_online=True, now_ts=40.0)
    assert any(a.alert_type == "bridge_online" for a in back.alerts)


def test_sanitized_metrics_never_expose_cmdline_or_environ():
    snap = collect_sanitized_health_metrics(scan_deadline_seconds=0.5)
    assert len(snap.top_processes) <= 5
    for proc in snap.top_processes:
        dumped = proc.model_dump()
        assert set(dumped.keys()) == {"pid", "name", "memory_percent"}
        assert "cmdline" not in dumped
        assert "environ" not in dumped


def test_mcp_tool_59_status_and_threshold_rbac():
    status_res = pc_health_watchdog(action="status", caller_role="viewer")
    assert status_res["ok"] is True
    assert "bridge_online" in status_res
    assert "cpu_percent" in status_res
    assert "ram_percent" in status_res
    assert "alerts" in status_res

    denied = pc_health_watchdog(action="set_thresholds", ram_threshold=85.0, caller_role="viewer")
    assert denied["ok"] is False
    assert denied["status_code"] == 403

    ok = pc_health_watchdog(action="set_thresholds", ram_threshold=85.0, caller_role="admin")
    assert ok["ok"] is True
    assert ok["thresholds"]["ram_percent"] == 85.0


@pytest.mark.asyncio
async def test_telegram_pchealth_command():
    sent: list[str] = []

    async def _send(_cid: str, txt: str, **_kw):
        sent.append(txt)

    res = await handle_pchealth_command("1", send_fn=_send)
    assert res["ok"] is True
    assert res["type"] == "pchealth"
    assert sent
