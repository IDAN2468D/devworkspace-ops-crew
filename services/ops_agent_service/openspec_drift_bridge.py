"""Thin bridge mapping `check_openspec_drift` output to `SpecDriftAndDocsAgent`."""

from __future__ import annotations

from typing import Any

from services.ops_agent_service.agents_governance import SpecDriftAndDocsAgent
from shared.events import KafkaEventBus
from shared.schemas_phase7 import SpecDriftReport


def _extract_drift_kwargs(
    drift_result: dict[str, Any],
    *,
    pr_number: int | None = None,
    queue_hitl: bool = True,
) -> dict[str, Any]:
    drifted_raw = drift_result.get("drifted_files") or []
    violations_raw = drift_result.get("violations") or []
    missing_raw = drift_result.get("missing_spec_updates") or []

    drifted_files: list[str] = []
    for item in drifted_raw:
        text = str(item).strip()
        if text and text not in drifted_files:
            drifted_files.append(text)

    violations: list[dict[str, Any]] = [
        dict(v) if isinstance(v, dict) else {"type": "openspec_violation", "message": str(v)}
        for v in violations_raw
    ]
    missing_spec_updates = [str(item).strip() for item in missing_raw if str(item).strip()]

    if drift_result.get("has_drift") and not (drifted_files or violations or missing_spec_updates):
        violations.append({
            "type": str(drift_result.get("error_code") or "openspec_drift"),
            "message": str(drift_result.get("summary") or "OpenSpec drift detected."),
        })

    return {
        "drifted_files": drifted_files,
        "line_limit_violations": violations,
        "missing_spec_updates": missing_spec_updates,
        "pr_number": pr_number,
        "queue_hitl": queue_hitl,
    }


def evaluate_openspec_drift(
    drift_result: dict[str, Any],
    *,
    agent: SpecDriftAndDocsAgent | None = None,
    pr_number: int | None = None,
    queue_hitl: bool = True,
) -> SpecDriftReport:
    """Convert a `check_openspec_drift` dict into a `SpecDriftReport`."""
    target_agent = agent or SpecDriftAndDocsAgent()
    kwargs = _extract_drift_kwargs(drift_result, pr_number=pr_number, queue_hitl=queue_hitl)
    return target_agent.inspect_drift(**kwargs)


async def evaluate_and_publish_openspec_drift(
    drift_result: dict[str, Any],
    *,
    agent: SpecDriftAndDocsAgent | None = None,
    event_bus: KafkaEventBus | None = None,
    pr_number: int | None = None,
    queue_hitl: bool = True,
) -> SpecDriftReport:
    """Convert a `check_openspec_drift` dict and optionally publish `spec.drift.detected`."""
    target_agent = agent or SpecDriftAndDocsAgent()
    kwargs = _extract_drift_kwargs(drift_result, pr_number=pr_number, queue_hitl=queue_hitl)
    return await target_agent.inspect_and_publish(event_bus=event_bus, **kwargs)
