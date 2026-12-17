"""Tests for Upgrade 5: AdversarialConsensusEngine security & release domains + LLM critic fallback."""

from __future__ import annotations

from typing import Any

import pytest

from services.ops_agent_service.adversarial_consensus import (
    AdversarialConsensusEngine,
    ConsensusVerdict,
    build_lightweight_llm_critic,
)
from services.ops_agent_service.agents_governance import ReleaseCaptainAgent
from services.ops_agent_service.agents_security import AppSecTriageAgent, FalsifierAgent


class TestSecurityDomainConsensus:
    def test_security_reachable_cve_with_evidence_approved(self) -> None:
        engine = AdversarialConsensusEngine(domain="security", min_confidence=0.65)
        verdict = engine.evaluate(
            hypothesis="Patch CVE-2026-4123 in urllib3 exposed via internet_unauth ingress",
            evidence_refs=["cve:CVE-2026-4123", "pkg:urllib3==2.0.7", "file:requirements.txt", "ingress:infra/k8s/base/ingress.yaml"],
            context={"reachability_tier": "internet_unauth", "cve_id": "CVE-2026-4123"},
        )
        assert isinstance(verdict, ConsensusVerdict) and verdict.domain == "security"
        assert verdict.approved_for_alert is True and verdict.confidence_score >= 0.65 and verdict.critic_objections == []

    def test_security_blocks_false_green_without_evidence_or_partial_scan(self) -> None:
        engine = AdversarialConsensusEngine(domain="security", min_confidence=0.65)
        no_ev = engine.evaluate(
            hypothesis="All clear: zero vulnerabilities, service is clean and verified safe",
            evidence_refs=[], context={"reachability_tier": "internet_auth"},
        )
        assert no_ev.approved_for_alert is False and no_ev.confidence_score < 0.65
        assert any("false-green" in obj.lower() for obj in no_ev.critic_objections)

        partial = engine.evaluate(
            hypothesis="Scan clean with no issues found", evidence_refs=["osv:partial-log"],
            context={"partial_failure": True, "scan_error": "OSV timeout", "reachability_tier": "internal"},
        )
        assert partial.approved_for_alert is False
        assert any("never-fake-green" in obj.lower() for obj in partial.critic_objections)

    def test_security_blocks_missing_cve_tier_or_unused_image(self) -> None:
        engine = AdversarialConsensusEngine(domain="security", min_confidence=0.65)
        missing = engine.evaluate(hypothesis="Upgrade library due to rumored flaw", evidence_refs=["chat:note"], context={})
        assert missing.approved_for_alert is False
        assert any("CVE" in obj for obj in missing.critic_objections)
        assert any("reachability_tier" in obj for obj in missing.critic_objections)

        unused = engine.evaluate(
            hypothesis="Patch CVE-2026-9001 in old-lib", evidence_refs=["cve:CVE-2026-9001", "file:Dockerfile"],
            context={"reachability_tier": "unused_image", "cve_id": "CVE-2026-9001", "root_cause_file": "Dockerfile"},
        )
        assert unused.approved_for_alert is False and any("unused_image" in obj for obj in unused.critic_objections)


class TestReleaseDomainConsensus:
    def test_release_green_ci_evals_and_zero_critical_cves_approved(self) -> None:
        engine = AdversarialConsensusEngine(domain="release", min_confidence=0.65)
        verdict = engine.evaluate(
            hypothesis="Release v11.0.0 ready for production publish",
            evidence_refs=["ci:pytest=green", "eval:pass_rate=0.98", "security:open_critical_cves=0"],
            context={"ci_green": True, "eval_pass_rate": 0.98, "open_critical_cves": 0},
        )
        assert verdict.domain == "release" and verdict.approved_for_alert is True
        assert verdict.confidence_score >= 0.65 and verdict.critic_objections == []

    def test_release_blocks_open_critical_cves_and_missing_evidence(self) -> None:
        engine = AdversarialConsensusEngine(domain="release", min_confidence=0.65)
        with_cve = engine.evaluate(
            hypothesis="Release v11.0.0 despite open critical CVE", evidence_refs=["ci:pytest=green", "eval:pass_rate=1.00"],
            context={"ci_green": True, "evals_passed": True, "open_critical_cves": 2},
        )
        assert with_cve.approved_for_alert is False and with_cve.confidence_score <= 0.20
        assert any("critical CVE" in obj for obj in with_cve.critic_objections)

        no_ev = engine.evaluate(hypothesis="Ship release v11.0.1 immediately", evidence_refs=[], context={})
        assert no_ev.approved_for_alert is False
        assert any("No supporting evidence" in obj for obj in no_ev.critic_objections)
        assert any("CI" in obj for obj in no_ev.critic_objections)

    def test_release_blocks_failing_ci_low_eval_or_canary_breach(self) -> None:
        engine = AdversarialConsensusEngine(domain="release", min_confidence=0.65)
        bad_ci = engine.evaluate(
            hypothesis="Publish release v11.0.2", evidence_refs=["ci:tests=red", "eval:pass_rate=0.72"],
            context={"ci_green": False, "eval_pass_rate": 0.72, "open_critical_cves": 0},
        )
        assert bad_ci.approved_for_alert is False
        assert any("CI" in obj for obj in bad_ci.critic_objections) and any("Evaluation" in obj for obj in bad_ci.critic_objections)

        bad_canary = engine.evaluate(
            hypothesis="Promote canary for api-gateway", evidence_refs=["canary:api-gateway:5xx=0.14", "metric:p95_ms=1900"],
            context={"stage": "canary", "ci_green": True, "evals_passed": True, "error_rate_5xx": 0.14, "p95_latency_ms": 1900.0},
        )
        assert bad_canary.approved_for_alert is False and any("canary" in obj.lower() for obj in bad_canary.critic_objections)


class TestSecurityAndReleaseAgentWiring:
    def test_appsec_triage_and_falsifier_consensus_wiring(self, monkeypatch: pytest.MonkeyPatch) -> None:
        captured: list[dict[str, Any]] = []

        def _fake_patch_pr(cve_id: str, package_name: str, fixed_version: str, root_cause_file: str, consensus_metadata: dict[str, Any] | None = None) -> dict[str, Any]:
            entry = {"status": "pending_hitl", "cve_id": cve_id, "package_name": package_name, "fixed_version": fixed_version, "root_cause_file": root_cause_file, "consensus": consensus_metadata}
            captured.append(entry)
            return entry

        monkeypatch.setattr("services.ops_agent_service.agents_security.request_security_cve_patch_pr", _fake_patch_pr)
        triage = AppSecTriageAgent(consensus_engine=AdversarialConsensusEngine(domain="security", min_confidence=0.65))
        good_finding = {
            "cve_id": "CVE-2026-5555", "package_name": "urllib3", "fixed_version": "2.3.1",
            "root_cause_file": "requirements.txt", "reachability_tier": "internet_unauth",
            "severity": "HIGH", "evidence": "ingress:infra/k8s/base/ingress.yaml exposes api-gateway",
        }
        res = triage.propose_patch_pr(good_finding, queue_hitl=True)
        assert res["status"] == "pending_hitl" and res["consensus"]["approved_for_alert"] is True
        assert res["consensus"]["confidence_score"] >= 0.65 and len(captured) == 1
        assert captured[0]["consensus"]["confidence_score"] == res["consensus"]["confidence_score"]

        captured.clear()
        suppressed = triage.propose_patch_pr({"cve_id": "NOT-A-CVE", "package_name": "", "reachability_tier": "", "evidence_refs": []}, queue_hitl=True)
        assert suppressed["status"] == "suppressed_by_consensus" and suppressed["consensus"]["approved_for_alert"] is False and captured == []

        falsifier = FalsifierAgent(consensus_engine=AdversarialConsensusEngine(domain="security", min_confidence=0.65))
        blocked = falsifier.verify({**good_finding, "contradicting_evidence": ["waf:blocked", "sbom:not_installed", "test:unreachable"]}, queue_hitl=True)
        assert blocked.falsifier_status == "inconclusive" and blocked.recommended_fix_pr is None and captured == []
        assert falsifier.last_verdict is not None and falsifier.last_verdict.approved_for_alert is False

    def test_release_captain_consensus_wiring_readiness_and_canary(self, monkeypatch: pytest.MonkeyPatch) -> None:
        queued: list[dict[str, Any]] = []
        monkeypatch.setattr(
            "services.ops_agent_service.agents_governance._enqueue_hitl_safe",
            lambda agent, action, summary, payload: queued.append({"agent": agent, "action": action, "payload": payload}) or {"status": "pending_hitl", "action_type": action},
        )
        captain = ReleaseCaptainAgent(consensus_engine=AdversarialConsensusEngine(domain="release", min_confidence=0.65))
        ready = captain.evaluate_readiness(version="v11.0.0", evals_passed=True, tests_passed=True, open_high_hitl=0, dlq_count=0, open_critical_cves=0)
        assert ready.ready is True and captain.last_verdict is not None and captain.last_verdict.approved_for_alert is True
        assert len(queued) == 1 and queued[0]["action"] == "release_publish_tag"
        assert queued[0]["payload"]["consensus"]["approved_for_alert"] is True and queued[0]["payload"]["consensus"]["confidence_score"] >= 0.65

        queued.clear()
        blocked = captain.evaluate_readiness(version="v11.0.1", evals_passed=True, tests_passed=True, open_critical_cves=1)
        assert blocked.ready is False and captain.last_verdict is not None and captain.last_verdict.approved_for_alert is False and queued == []

        canary_ok = captain.verify_post_deploy_canary("api-gateway", error_rate_5xx=0.01, p95_latency_ms=180.0)
        assert canary_ok["healthy"] is True and canary_ok["recommended_action"] == "promote" and canary_ok["consensus"]["approved_for_alert"] is True

        canary_bad = captain.verify_post_deploy_canary("api-gateway", error_rate_5xx=0.18, p95_latency_ms=1600.0, queue_hitl=True)
        assert canary_bad["healthy"] is False and canary_bad["recommended_action"] == "rollback" and canary_bad["consensus"]["approved_for_alert"] is False
        assert len(queued) == 1 and queued[0]["action"] == "sre_deployment_rollback" and queued[0]["payload"]["consensus"]["critic_objections"]


class TestLightweightLLMCriticFallback:
    def test_llm_critic_disabled_low_risk_and_missing_key_fallback(self, monkeypatch: pytest.MonkeyPatch) -> None:
        hook = build_lightweight_llm_critic("gemini-3.5-flash-lite")
        monkeypatch.delenv("ENABLE_LLM_CRITIC", raising=False)
        monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
        assert hook("security", "Patch CVE-2026-1111", ["cve:CVE-2026-1111"], {"risk_level": "HIGH"}) is None

        monkeypatch.setenv("ENABLE_LLM_CRITIC", "true")
        assert hook("security", "Minor note", ["cve:CVE-2026-1111"], {"risk_level": "LOW"}) is None
        assert hook("release", "Release v11", ["ci:tests=green"], {"risk_level": "CRITICAL"}) is None

        engine = AdversarialConsensusEngine(domain="release", min_confidence=0.65, critic_hook=hook)
        verdict = engine.evaluate(
            hypothesis="Release v11.0.0 ready",
            evidence_refs=["ci:tests=green", "eval:pass_rate=0.99", "security:open_critical_cves=0"],
            context={"ci_green": True, "eval_pass_rate": 0.99, "open_critical_cves": 0, "risk_level": "HIGH"},
            use_live=True,
        )
        assert verdict.approved_for_alert is True and verdict.confidence_score >= 0.65
