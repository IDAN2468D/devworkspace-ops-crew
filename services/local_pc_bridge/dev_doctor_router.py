"""Loopback-only HMAC-protected FastAPI router for Local Dev Environment Doctor."""

from __future__ import annotations

import logging
import socket
from pathlib import Path

from fastapi import APIRouter, Query

from shared.events_topics import TOPIC_DEV_DOCTOR_REPORTED
from shared.schemas_dev_doctor import (
    DoctorCheckItem,
    DoctorRemediationSuggestion,
    DoctorReport,
    DoctorScope,
    DoctorStatus,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/pc/doctor", tags=["local-dev-env-doctor"])

ALLOWLISTED_DEV_PORTS: dict[int, str] = {
    8000: "api_gateway_8000",
    8001: "ops_agent_8001",
    8080: "mcp_proxy_8080",
    8091: "control_plane_8091",
    8787: "pc_bridge_8787",
}


def _probe_local_port(port: int, timeout: float = 0.25) -> bool:
    if port not in ALLOWLISTED_DEV_PORTS:
        return False
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout):
            return True
    except OSError:
        return False


def _parse_env_key_states(path: Path) -> dict[str, bool]:
    """Extract ONLY key names and whether a non-empty value exists — never return values."""
    states: dict[str, bool] = {}
    if not path.exists():
        return states
    for raw_line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        clean_key = key.strip()
        if clean_key.startswith("export "):
            clean_key = clean_key[7:].strip()
        if clean_key:
            states[clean_key] = bool(val.strip().strip('"').strip("'"))
    return states


def run_env_parity_check(repo_root: Path) -> tuple[DoctorCheckItem, list[str], list[str]]:
    """Compare .env.example vs .env by key name ONLY (zero secret values exposed)."""
    example_keys = set(_parse_env_key_states(repo_root / ".env.example").keys())
    env_states = _parse_env_key_states(repo_root / ".env")
    missing_keys = sorted(k for k in example_keys if k not in env_states)
    empty_keys = sorted(k for k in example_keys if k in env_states and not env_states[k])
    status: DoctorStatus = "fail" if missing_keys else ("warn" if empty_keys else "pass")
    suggestion = None
    if missing_keys or empty_keys:
        suggestion = DoctorRemediationSuggestion(
            check_name="env_parity",
            title="Review missing/empty .env keys against .env.example",
            command_hint="Inspect .env.example and populate missing keys locally",
            requires_hitl=True,
            auto_executed=False,
            risk_level="MEDIUM",
        )
    detail = (
        f"missing={len(missing_keys)}, empty={len(empty_keys)}"
        if (missing_keys or empty_keys)
        else "All .env.example keys are present and set"
    )
    item = DoctorCheckItem(
        name="env_parity",
        category="env",
        status=status,
        detail=detail,
        metadata={"missing_keys": missing_keys, "empty_keys": empty_keys, "checked_count": len(example_keys)},
        remediation_suggestion=suggestion,
    )
    return item, missing_keys, empty_keys


def collect_doctor_report(
    scope: DoctorScope = "all",
    *,
    repo_root: Path | None = None,
    port_probe_fn: object | None = None,
) -> DoctorReport:
    """Build a secret-safe diagnostic report bounded to allowlisted local DevWorkspace ports."""
    root = repo_root or Path.cwd()
    probe = port_probe_fn if callable(port_probe_fn) else _probe_local_port
    checks: list[DoctorCheckItem] = []
    missing_keys: list[str] = []
    empty_keys: list[str] = []

    if scope in ("all", "ports"):
        for port, label in ALLOWLISTED_DEV_PORTS.items():
            reachable = bool(probe(port))
            rem = None if reachable else DoctorRemediationSuggestion(
                check_name=label,
                title=f"Restart or inspect local service on 127.0.0.1:{port}",
                command_hint=f"Check listener on port {port} after HITL approval",
                requires_hitl=True,
                auto_executed=False,
                risk_level="MEDIUM",
            )
            checks.append(DoctorCheckItem(
                name=label,
                category="ports",
                status="pass" if reachable else "fail",
                detail="reachable" if reachable else f"127.0.0.1:{port} unreachable",
                metadata={"port": port, "reachable": reachable},
                remediation_suggestion=rem,
            ))

    if scope in ("all", "bridge"):
        bridge_ok = bool(probe(8787))
        rem = None if bridge_ok else DoctorRemediationSuggestion(
            check_name="pc_bridge_health",
            title="Start Local PC Bridge on 127.0.0.1:8787",
            command_hint="pwsh scripts/start_pc_bridge.ps1",
            requires_hitl=True,
            auto_executed=False,
            risk_level="MEDIUM",
        )
        checks.append(DoctorCheckItem(
            name="pc_bridge_health",
            category="bridge",
            status="pass" if bridge_ok else "fail",
            detail="bridge online" if bridge_ok else "bridge offline on 127.0.0.1:8787",
            metadata={"port": 8787, "online": bridge_ok},
            remediation_suggestion=rem,
        ))

    if scope in ("all", "env"):
        env_item, missing_keys, empty_keys = run_env_parity_check(root)
        checks.append(env_item)

    overall: DoctorStatus = "pass"
    if any(c.status == "fail" for c in checks):
        overall = "fail"
    elif any(c.status == "warn" for c in checks):
        overall = "warn"
    remediations = [c.remediation_suggestion for c in checks if c.remediation_suggestion is not None]
    logger.info("topic=%s scope=%s overall=%s checks=%d", TOPIC_DEV_DOCTOR_REPORTED, scope, overall, len(checks))
    return DoctorReport(
        ok=True,
        scope=scope,
        overall_status=overall,
        checks=checks,
        missing_keys=missing_keys,
        empty_keys=empty_keys,
        remediation_suggestions=remediations,
    )


@router.get("/report", response_model=DoctorReport)
def pc_doctor_report(scope: DoctorScope = Query(default="all")) -> DoctorReport:
    """Return a sanitized DevWorkspace diagnostic report without secret values."""
    return collect_doctor_report(scope=scope)
