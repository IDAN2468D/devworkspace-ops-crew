"""Phase 7 Step 7.2 test suite: AppSec Triage + Falsifier, MCP Security Tools, Durable Execution & HITL Policies."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from services.hitl_service import handlers as hitl_handlers
from services.hitl_service.handlers_phase7 import APPROVED_LEARNINGS, PHASE7_HANDLERS
from services.hitl_service.policy_engine import HITLPolicyEngine, RiskLevel
from services.mcp_server_service.tools_security import (
    check_ingress_reachability,
    reset_mock_security_store,
    scan_dependencies_osv,
    set_mock_security_data,
    verify_spec_drift,
)
from services.ops_agent_service.agents_security import (
    AppSecTriageAgent,
    FalsifierAgent,
    run_security_triage_chain,
)
from services.ops_agent_service.durable_runner import DurableExecutionRunner, InMemoryDurableRunner
from shared.events import TOPIC_SECURITY_CVE_VERIFIED, KafkaEventBus


@pytest.fixture(autouse=True)
def _reset_security_mocks():
    reset_mock_security_store()
    yield
    reset_mock_security_store()


# ---------------------------------------------------------------------------
# 1. MCP Security Tools (`services/mcp_server_service/tools_security.py`)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_scan_dependencies_osv_offline_and_never_fake_green(tmp_path: Path):
    req_file = tmp_path / "requirements.txt"
    req_file.write_text("certifi==2024.2.2\nfastapi==0.115.0\n", encoding="utf-8")

    ok_res = await scan_dependencies_osv(requirements_path=str(req_file), live=False)
    assert ok_res["mode"] == "mock"
    assert ok_res["partial_failure"] is False
    assert ok_res["scan_status"] == "complete"
    assert ok_res["packages_scanned"] == 2
    assert len(ok_res["findings"]) >= 1

    # Missing file -> Never fake green!
    missing_res = await scan_dependencies_osv(requirements_path=str(tmp_path / "missing.txt"), live=False)
    assert missing_res["partial_failure"] is True
    assert missing_res["scan_status"] == "incomplete"
    assert len(missing_res["errors"]) >= 1

    # Live failure -> partial_failure=True, scan_status="incomplete"
    live_missing = await scan_dependencies_osv(requirements_path=str(tmp_path / "missing.txt"), live=True)
    assert live_missing["partial_failure"] is True
    assert live_missing["scan_status"] == "incomplete"


@pytest.mark.asyncio
async def test_check_ingress_reachability_tiers(tmp_path: Path):
    # Real repo: api-gateway in ingress, ops-agent-service internal Dockerfile, ghost unused
    gw = await check_ingress_reachability("api-gateway")
    assert gw["reachability_tier"] in {"internet_unauth", "internet_auth"}
    assert gw["exposed_in_ingress"] is True
    assert "api-gateway" in gw["evidence"]

    internal = await check_ingress_reachability("ops-agent-service")
    assert internal["reachability_tier"] == "internal"
    assert internal["exposed_in_ingress"] is False

    unused = await check_ingress_reachability("nonexistent-ghost-service")
    assert unused["reachability_tier"] == "unused_image"
    assert unused["exposed_in_ingress"] is False

    # Synthetic unauth ingress file
    ing = tmp_path / "ingress.yaml"
    ing.write_text("backend:\n  service:\n    name: public-api\n", encoding="utf-8")
    pub = await check_ingress_reachability("public-api", ingress_path=str(ing), repo_root=str(tmp_path))
    assert pub["reachability_tier"] == "internet_unauth"

    # Mock override
    set_mock_security_data(
        reachability={"custom-svc": {"reachability_tier": "internet_auth", "evidence": "OAuth2 proxy"}}
    )
    mocked = await check_ingress_reachability("custom-svc")
    assert mocked["reachability_tier"] == "internet_auth"

    with pytest.raises(ValueError, match="service_name"):
        await check_ingress_reachability("   ")


@pytest.mark.asyncio
async def test_verify_spec_drift_loc_ceiling_and_missing_spec(tmp_path: Path):
    spec = tmp_path / "SPEC.md"
    spec.write_text("# Spec\n", encoding="utf-8")
    good_py = tmp_path / "good.py"
    good_py.write_text("x = 1\n" * 50, encoding="utf-8")
    bad_py = tmp_path / "too_long.py"
    bad_py.write_text("x = 1\n" * 205, encoding="utf-8")

    ok = await verify_spec_drift(
        repo_root=str(tmp_path), spec_path=str(spec), max_lines=200, target_paths=[str(good_py)]
    )
    assert ok["passed"] is True
    assert ok["line_limit_violations"] == []

    fail = await verify_spec_drift(
        repo_root=str(tmp_path),
        spec_path=str(tmp_path / "NO_SPEC.md"),
        max_lines=200,
        pr_number=77,
        target_paths=[str(good_py), str(bad_py)],
    )
    assert fail["passed"] is False
    assert fail["pr_number"] == 77
    assert len(fail["line_limit_violations"]) == 1
    assert fail["line_limit_violations"][0]["lines"] == 205
    assert len(fail["missing_spec_updates"]) == 1


# ---------------------------------------------------------------------------
# 2. AppSecTriageAgent + FalsifierAgent Chain (`agents_security.py`)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_appsec_triage_and_falsifier_chain_gating(monkeypatch: pytest.MonkeyPatch):
    hitl_queued: list[dict[str, Any]] = []

    def _fake_patch_pr(cve_id: str, package_name: str, fixed_version: str, root_cause_file: str) -> dict[str, Any]:
        entry = {
            "status": "pending_hitl",
            "action_type": "security_cve_patch_pr",
            "cve_id": cve_id,
            "package_name": package_name,
            "fixed_version": fixed_version,
            "root_cause_file": root_cause_file,
        }
        hitl_queued.append(entry)
        return entry

    monkeypatch.setattr("services.ops_agent_service.agents_security.request_security_cve_patch_pr", _fake_patch_pr)

    findings = [
        {
            "cve_id": "CVE-2026-UNUSED",
            "package_name": "old-lib",
            "affected_services": ["legacy-job"],
            "reachability_tier": "unused_image",
            "severity": "CRITICAL",
            "evidence": "Found in unused base image",
            "root_cause_file": "Dockerfile",
        },
        {
            "cve_id": "CVE-2026-PARTIAL",
            "package_name": "httpx",
            "affected_services": ["api-gateway"],
            "reachability_tier": "internet_auth",
            "severity": "HIGH",
            "partial_failure": True,
            "scan_error": "OSV timeout",
            "evidence": "",
            "root_cause_file": "requirements.txt",
        },
        {
            "cve_id": "CVE-2026-REAL",
            "package_name": "urllib3",
            "affected_services": ["api-gateway"],
            "reachability_tier": "internet_unauth",
            "severity": "HIGH",
            "fixed_version": "2.3.0",
            "evidence": "Exposed via infra/k8s/base/ingress.yaml without auth",
            "root_cause_file": "requirements.txt",
        },
        {
            "cve_id": "CVE-2026-NO-IMPORT",
            "package_name": "unused-pkg",
            "affected_services": ["ops-agent-service"],
            "reachability_tier": "internal",
            "package_imported": False,
            "evidence": "In lockfile only",
            "root_cause_file": "requirements.txt",
        },
    ]

    # Verify prioritization order: internet_unauth > internet_auth > internal > unused_image
    ranked = AppSecTriageAgent().prioritize(findings)
    assert [r["cve_id"] for r in ranked] == [
        "CVE-2026-REAL",
        "CVE-2026-PARTIAL",
        "CVE-2026-NO-IMPORT",
        "CVE-2026-UNUSED",
    ]
    assert ranked[1].get("evidence_missing") is True

    bus = KafkaEventBus(service_name="ops-test", enabled=False)
    verdicts = await run_security_triage_chain(findings, event_bus=bus, queue_hitl=True)
    by_cve = {v.cve_id: v for v in verdicts}

    # Confirmed reachable CVE -> emitted to Kafka & queued via HITL
    assert by_cve["CVE-2026-REAL"].falsifier_status == "confirmed"
    assert by_cve["CVE-2026-REAL"].recommended_fix_pr is not None
    assert len(hitl_queued) == 1
    assert hitl_queued[0]["cve_id"] == "CVE-2026-REAL"

    # Disproved false positives -> NOT emitted, no fix PR
    assert by_cve["CVE-2026-UNUSED"].falsifier_status == "disproved"
    assert by_cve["CVE-2026-UNUSED"].recommended_fix_pr is None
    assert by_cve["CVE-2026-NO-IMPORT"].falsifier_status == "disproved"

    # Partial failure -> Never fake green (inconclusive), NOT emitted
    assert by_cve["CVE-2026-PARTIAL"].falsifier_status == "inconclusive"
    assert "Never-fake-green" in by_cve["CVE-2026-PARTIAL"].evidence

    # ONLY the 1 confirmed CVE published to TOPIC_SECURITY_CVE_VERIFIED
    assert len(bus.published_events) == 1
    topic, event = bus.published_events[0]
    assert topic == TOPIC_SECURITY_CVE_VERIFIED
    assert event.payload["cve_id"] == "CVE-2026-REAL"

    # Missing evidence without partial_failure -> also inconclusive (Never fake green)
    no_ev = FalsifierAgent().verify(
        {"cve_id": "CVE-2026-NO-EV", "package_name": "pkg", "reachability_tier": "internal", "evidence": ""},
        queue_hitl=False,
    )
    assert no_ev.falsifier_status == "inconclusive"


# ---------------------------------------------------------------------------
# 3. Durable Execution Crash Recovery (`durable_runner.py`)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_durable_runner_crash_recovery_zero_duplicate_execution():
    runner = InMemoryDurableRunner()
    call_counts = {"step1": 0, "step2": 0, "step3": 0}
    should_crash = {"step2": True}

    def step1(val: int) -> int:
        call_counts["step1"] += 1
        return val + 10

    async def step2(val: int) -> int:
        call_counts["step2"] += 1
        if should_crash["step2"]:
            should_crash["step2"] = False
            raise RuntimeError("Simulated pod crash mid-workflow")
        return val * 2

    def step3(val: int) -> int:
        call_counts["step3"] += 1
        return val + 5

    steps = [("step1", step1), ("step2", step2), ("step3", step3)]

    # Attempt 1: crashes at step2 after step1 completes
    with pytest.raises(RuntimeError, match="Simulated pod crash"):
        await runner.arun_workflow("wf-crash-1", steps, initial_input=5)

    assert runner.get_status("wf-crash-1") == "failed"
    assert call_counts == {"step1": 1, "step2": 1, "step3": 0}

    # Attempt 2: resumes from step2; step1 MUST NOT re-execute (0% duplicate execution)
    result = await runner.arun_workflow("wf-crash-1", steps, initial_input=5)
    assert result["status"] == "completed"
    assert result["result"] == 35  # ((5 + 10) * 2) + 5
    assert call_counts == {"step1": 1, "step2": 2, "step3": 1}
    assert runner.recovery_count == 1
    journal = runner.get_journal("wf-crash-1")
    assert journal["step1"].executions == 1
    assert journal["step1"].replays == 1

    # DurableExecutionRunner defaults cleanly to memory backend when DBOS_ENABLED=false
    default_runner = DurableExecutionRunner(enabled=False)
    assert default_runner.backend == "memory"
    sync_out = default_runner.run_workflow("wf-sync-1", [("double", lambda x: x * 2)], initial_input=7)
    assert sync_out["result"] == 14


# ---------------------------------------------------------------------------
# 4. Phase 7 HITL Policies (`policies.yaml`) & Offline Handlers (`handlers_phase7.py`)
# ---------------------------------------------------------------------------


def test_phase7_hitl_policies_and_offline_handlers():
    engine = HITLPolicyEngine()

    expected_policies = {
        "save_learning": (RiskLevel.MEDIUM, 86400, False),
        "sre_deployment_rollback": (RiskLevel.HIGH, 900, False),
        "security_cve_patch_pr": (RiskLevel.HIGH, 3600, False),
        "finops_router_policy_update": (RiskLevel.MEDIUM, 3600, False),
        "docs_drift_pr": (RiskLevel.MEDIUM, 7200, True),
        "release_publish_tag": (RiskLevel.HIGH, 1800, False),
    }

    for action_type, (risk, ttl, allow_auto) in expected_policies.items():
        rule = engine.get_rule(action_type)
        assert rule.risk_level == risk
        assert rule.ttl_seconds == ttl
        assert rule.allow_auto_approve is allow_auto

        eval_res = engine.evaluate(action_type, auto_approve=True)
        assert eval_res.auto_approve_allowed is allow_auto
        if risk == RiskLevel.HIGH:
            assert eval_res.auto_approve_allowed is False

    # Verify all 6 handlers are registered and execute offline with rollback_payload
    APPROVED_LEARNINGS.clear()
    sample_payloads: dict[str, dict[str, Any]] = {
        "save_learning": {"title": "Cache hit fix", "domain": "finops", "actionable_rule": "Enable semantic cache"},
        "sre_deployment_rollback": {"service_name": "ops-agent-service", "target_revision": "rev-41"},
        "security_cve_patch_pr": {"cve_id": "CVE-2026-1", "package_name": "urllib3", "fixed_version": "2.3.0"},
        "finops_router_policy_update": {"tenant_id": "t1", "policy_patch": {"default_model": "gemini-flash-lite"}},
        "docs_drift_pr": {"drifted_files": ["SPEC.md"], "title": "docs: sync SPEC"},
        "release_publish_tag": {"version": "v7.0.0", "release_notes": "Phase 7 autonomous ops"},
    }
    for action_type, payload in sample_payloads.items():
        assert action_type in PHASE7_HANDLERS
        assert action_type in hitl_handlers.ACTION_HANDLERS
        res = hitl_handlers.ACTION_HANDLERS[action_type](payload)
        assert res["mode"] == "dry_run"
        assert "rollback_payload" in res
    assert len(APPROVED_LEARNINGS) == 1
