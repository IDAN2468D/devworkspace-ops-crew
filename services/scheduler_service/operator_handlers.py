"""Handlers for Step 7.3 proactive operator workflows (Pre-Meeting, Weekly DLQ, Daily CVE, Post-Deploy Canary)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx

from services.mcp_server_service.tools_security import (
    check_ingress_reachability,
    scan_dependencies_osv,
)
from services.mcp_server_service.tools_sre import check_service_graph, query_prometheus_instant
from services.scheduler_service.config import SchedulerSettings, get_scheduler_settings
from shared.events import (
    TOPIC_SECURITY_CVE_VERIFIED,
    TOPIC_SRE_INCIDENT_DIAGNOSED,
    KafkaEventBus,
)


async def run_pre_meeting_dossier(
    client: httpx.AsyncClient | None = None,
    payload: dict[str, Any] | None = None,
    settings: SchedulerSettings | None = None,
    event_bus: KafkaEventBus | None = None,
) -> dict[str, Any]:
    """Build a pre-meeting context dossier 30m before a calendar event (with offline fallback)."""
    _ = (client, settings, event_bus)
    p = dict(payload or {})
    meeting = p.get("meeting") or {"meeting_id": "mtg_default", "title": "Engineering Ops Sync", "attendees": ["eng-lead@devworkspace.local"], "starts_in_minutes": 30}
    specs = list(p.get("mock_specs") or ["SPEC_PHASE7.md", "PLAN_PHASE7.md"])
    items = list(p.get("mock_open_items") or ["Review active HITL queue", "Check SRE latency SLO"])
    return {
        "job": "pre_meeting_dossier",
        "mode": "mock" if (p.get("use_mock", True) or client is None) else "live",
        "generated_at": datetime.now(UTC).isoformat(),
        "meeting_id": str(meeting.get("meeting_id") or "mtg_unknown"),
        "title": str(meeting.get("title") or "Untitled Meeting"),
        "attendees": list(meeting.get("attendees") or []),
        "related_specs": specs,
        "open_items": items,
        "dossier_summary": f"Pre-meeting brief for '{meeting.get('title')}' with {len(specs)} SPEC ref(s) and {len(items)} open item(s).",
    }


def export_dlq_eval_scenarios(dlq_events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Convert recurring DLQ failures into deterministic eval scenario stubs for evals/datasets/."""
    return [
        {
            "id": f"dlq_postmortem_{idx:02d}",
            "source_topic": str(evt.get("original_topic") or evt.get("topic") or "ops.dlq"),
            "prompt": f"Investigate recurring DLQ failure on {evt.get('original_topic') or evt.get('topic') or 'ops.dlq'}: {evt.get('error') or 'unknown_error'}",
            "expected_agent": "IncidentSREAgent",
        }
        for idx, evt in enumerate(dlq_events[:10], start=1)
    ]


async def run_weekly_dlq_postmortem(
    client: httpx.AsyncClient | None = None,
    payload: dict[str, Any] | None = None,
    settings: SchedulerSettings | None = None,
    event_bus: KafkaEventBus | None = None,
) -> dict[str, Any]:
    """Analyze weekly ops.dlq events, distill postmortem summary, and build eval scenarios."""
    _ = (client, settings, event_bus)
    p = dict(payload or {})
    dlq_events = [e for e in (p.get("mock_dlq_events") or []) if isinstance(e, dict)]
    by_topic: dict[str, int] = {}
    for evt in dlq_events:
        topic = str(evt.get("original_topic") or evt.get("topic") or "unknown")
        by_topic[topic] = by_topic.get(topic, 0) + 1
    scenarios = export_dlq_eval_scenarios(dlq_events)
    return {
        "job": "weekly_dlq_postmortem",
        "mode": "mock" if (p.get("use_mock", True) or client is None) else "live",
        "generated_at": datetime.now(UTC).isoformat(),
        "total_dlq_events": len(dlq_events),
        "by_topic": by_topic,
        "eval_scenarios_generated": len(scenarios),
        "eval_scenarios": scenarios,
        "postmortem_summary": f"Distilled {len(dlq_events)} DLQ event(s) across {len(by_topic)} topic(s) into {len(scenarios)} eval scenario(s).",
    }


async def run_daily_cve_sweep(
    client: httpx.AsyncClient | None = None,
    payload: dict[str, Any] | None = None,
    settings: SchedulerSettings | None = None,
    event_bus: KafkaEventBus | None = None,
) -> dict[str, Any]:
    """Run daily OSV dependency scan + K8s ingress reachability classification."""
    _ = (client, settings)
    p = dict(payload or {})
    scan = await scan_dependencies_osv(requirements_path=str(p.get("requirements_path") or "requirements.txt"), live=bool(p.get("live", False)))
    services = list(p.get("services") or ["api-gateway", "ops-agent-service"])
    reachability = {svc: await check_ingress_reachability(svc) for svc in services}
    findings = list(scan.get("findings") or [])
    exposed = [s for s, info in reachability.items() if info.get("reachability_tier") in {"internet_unauth", "internet_auth"}]

    event_published = False
    if findings and exposed and not scan.get("partial_failure") and event_bus is not None:
        await event_bus.publish(
            topic=TOPIC_SECURITY_CVE_VERIFIED,
            event_type="operator.cve.sweep",
            key="daily_cve_sweep",
            payload={"findings_count": len(findings), "exposed_services": exposed, "findings": findings[:5]},
        )
        event_published = True

    return {
        "job": "daily_cve_sweep",
        "mode": scan.get("mode", "mock"),
        "checked_at": datetime.now(UTC).isoformat(),
        "scan_status": scan.get("scan_status", "complete"),
        "partial_failure": bool(scan.get("partial_failure", False)),
        "findings_count": len(findings),
        "exposed_services": exposed,
        "reachability": reachability,
        "event_published": event_published,
    }


async def run_post_deploy_canary(
    client: httpx.AsyncClient | None = None,
    payload: dict[str, Any] | None = None,
    settings: SchedulerSettings | None = None,
    event_bus: KafkaEventBus | None = None,
) -> dict[str, Any]:
    """Verify post-deploy canary metrics (error rate, service graph) 10m after release."""
    _ = (client, settings or get_scheduler_settings())
    p = dict(payload or {})
    service_name = str(p.get("service_name") or "ops-agent-service")
    version = str(p.get("version") or "v7.0.0-rc1")
    use_mock = bool(p.get("use_mock", True))
    max_err = float(p.get("max_error_rate", 0.05))

    prom = await query_prometheus_instant(f"http_requests_error_rate{{service='{service_name}'}}", use_mock=use_mock)
    graph = await check_service_graph(service_name=service_name, use_mock=use_mock)
    observed_err = float(p.get("mock_error_rate", 0.0))
    if "mock_error_rate" not in p:
        for item in prom.get("data", {}).get("result") or []:
            if item.get("metric", {}).get("__name__") == "http_requests_error_rate":
                observed_err = max(observed_err, float((item.get("value") or [0, "0"])[1]))

    unhealthy_edges = list(graph.get("unhealthy_edges") or [])
    healthy = observed_err <= max_err and not unhealthy_edges
    recommendation = "promote" if healthy else "rollback"
    if not healthy and event_bus is not None:
        await event_bus.publish(
            topic=TOPIC_SRE_INCIDENT_DIAGNOSED,
            event_type="operator.canary.failed",
            key=service_name,
            payload={"service_name": service_name, "version": version, "error_rate": observed_err, "recommendation": recommendation},
        )
    return {
        "job": "post_deploy_canary",
        "service_name": service_name,
        "version": version,
        "checked_at": datetime.now(UTC).isoformat(),
        "observed_error_rate": observed_err,
        "max_error_rate": max_err,
        "unhealthy_edges_count": len(unhealthy_edges),
        "canary_healthy": healthy,
        "recommendation": recommendation,
    }
