"""MCP Gateway tool #63: dev_env_doctor (Read-Only, zero secret values)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from services.local_pc_bridge.dev_doctor_router import collect_doctor_report
from shared.events_topics import TOPIC_DEV_DOCTOR_REPORTED
from shared.schemas_dev_doctor import DoctorScope

_VALID_SCOPES: frozenset[str] = frozenset({"all", "ports", "env", "bridge"})


def dev_env_doctor(
    scope: str = "all",
    repo_root: str | None = None,
    event_bus: Any | None = None,
) -> dict[str, Any]:
    """Run a secret-safe local DevWorkspace environment diagnostic (MCP #63)."""
    norm_scope = (scope or "all").strip().lower()
    if norm_scope not in _VALID_SCOPES:
        return {
            "ok": False,
            "status_code": 400,
            "error_code": "INVALID_SCOPE",
            "allowed_scopes": sorted(_VALID_SCOPES),
        }
    typed_scope: DoctorScope = norm_scope  # type: ignore[assignment]
    root = Path(repo_root) if repo_root else None
    report = collect_doctor_report(scope=typed_scope, repo_root=root)
    published = False
    if event_bus is not None and hasattr(event_bus, "append"):
        event_bus.append({
            "topic": TOPIC_DEV_DOCTOR_REPORTED,
            "payload": {
                "scope": report.scope,
                "overall_status": report.overall_status,
                "check_count": len(report.checks),
                "missing_key_count": len(report.missing_keys),
            },
        })
        published = True
    report.event_published = published
    return report.model_dump(mode="json")
