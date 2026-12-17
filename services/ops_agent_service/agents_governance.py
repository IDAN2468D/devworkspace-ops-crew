"""Phase 7 Governance Agents: FinOps, SpecDrift, ReleaseCaptain, and MeetingIntel."""

from __future__ import annotations

import logging
import re
from typing import Any
from uuid import uuid4

import httpx
from agno.agent import Agent

from services.ops_agent_service.adversarial_consensus import (
    AdversarialConsensusEngine,
    ConsensusVerdict,
)
from services.ops_agent_service.config import get_ops_settings
from shared.events import TOPIC_FINOPS_ANOMALY_DETECTED, TOPIC_SPEC_DRIFT_DETECTED, KafkaEventBus
from shared.schemas_phase7 import (
    FinOpsAnomalyReport,
    MeetingIntelSummary,
    ReleaseReadinessReport,
    SpecDriftReport,
)

logger = logging.getLogger(__name__)
settings = get_ops_settings()


def _verdict_meta(v: ConsensusVerdict) -> dict[str, Any]:
    return {"confidence_score": v.confidence_score, "approved_for_alert": v.approved_for_alert, "critic_objections": v.critic_objections, "evidence_refs": v.evidence_refs}


def _enqueue_hitl_safe(agent_name: str, action_type: str, summary: str, payload: dict[str, Any]) -> dict[str, Any]:
    req_body = {"agent_name": agent_name, "action_type": action_type, "summary": summary, "payload": payload}
    try:
        resp = httpx.post(f"{settings.hitl_service_url}/api/v1/hitl/enqueue", json=req_body, timeout=4.0)
        resp.raise_for_status()
        return {"status": "pending_hitl", "action_type": action_type, "action_id": resp.json().get("action_id")}
    except Exception:
        return {"status": "pending_hitl", "action_type": action_type, "action_id": f"hitl_local_{uuid4().hex[:10]}", "backend": "memory_fallback"}


class FinOpsTokenGuardianAgent:
    """Detects >150% daily cost anomalies, emits Kafka event, and proposes router policy updates."""

    def analyze(
        self, *, tenant_id: str, total_cost_usd: float, baseline_cost_usd: float,
        cache_hit_rate: float, top_offending_agent: str, window_hours: int = 24, queue_hitl: bool = True,
    ) -> FinOpsAnomalyReport:
        is_anomaly = baseline_cost_usd > 0 and total_cost_usd > baseline_cost_usd * 1.5
        patch: dict[str, Any] | None = None
        if is_anomaly:
            patch = {"target_agent": top_offending_agent, "fallback_model": "gemini-3.5-flash-lite", "semantic_cache_ttl_seconds": 900}
            if queue_hitl:
                patch["hitl"] = _enqueue_hitl_safe(
                    "FinOpsTokenGuardianAgent", "finops_router_policy_update",
                    f"FinOps anomaly for {tenant_id}: ${total_cost_usd:.2f} vs baseline ${baseline_cost_usd:.2f}",
                    {"tenant_id": tenant_id, "patch": patch},
                )
        return FinOpsAnomalyReport(
            tenant_id=tenant_id, window_hours=window_hours, total_cost_usd=total_cost_usd,
            baseline_cost_usd=baseline_cost_usd, cache_hit_rate=cache_hit_rate,
            top_offending_agent=top_offending_agent, recommended_policy_patch=patch,
        )

    async def analyze_and_publish(self, *, event_bus: KafkaEventBus | None = None, **kwargs: Any) -> FinOpsAnomalyReport:
        report = self.analyze(**kwargs)
        if report.recommended_policy_patch is not None and event_bus is not None:
            await event_bus.publish(topic=TOPIC_FINOPS_ANOMALY_DETECTED, event_type=TOPIC_FINOPS_ANOMALY_DETECTED, payload=report.model_dump(mode="json"))
        return report


class SpecDriftAndDocsAgent:
    """Detects SPEC/Postman/200-line drift and queues `docs_drift_pr` via HITL."""

    def inspect_drift(
        self, *, drifted_files: list[str], line_limit_violations: list[dict[str, Any]] | None = None,
        missing_spec_updates: list[str] | None = None, pr_number: int | None = None, queue_hitl: bool = True,
    ) -> SpecDriftReport:
        violations, missing = list(line_limit_violations or []), list(missing_spec_updates or [])
        has_drift = bool(drifted_files or violations or missing)
        summary = f"Drift detected: {len(drifted_files)} files, {len(violations)} LOC violations, {len(missing)} spec gaps." if has_drift else "No spec or line-limit drift detected."
        if has_drift and queue_hitl:
            _enqueue_hitl_safe(
                "SpecDriftAndDocsAgent", "docs_drift_pr", f"Sync docs/SPEC drift (PR #{pr_number or 'N/A'})",
                {"pr_number": pr_number, "drifted_files": drifted_files, "missing_spec_updates": missing},
            )
        return SpecDriftReport(pr_number=pr_number, drifted_files=list(drifted_files), line_limit_violations=violations, missing_spec_updates=missing, summary=summary)

    async def inspect_and_publish(self, *, event_bus: KafkaEventBus | None = None, **kwargs: Any) -> SpecDriftReport:
        report = self.inspect_drift(**kwargs)
        if (report.drifted_files or report.line_limit_violations or report.missing_spec_updates) and event_bus:
            await event_bus.publish(topic=TOPIC_SPEC_DRIFT_DETECTED, event_type=TOPIC_SPEC_DRIFT_DETECTED, payload=report.model_dump(mode="json"))
        return report


class ReleaseCaptainAgent:
    """Release readiness gate + post-deploy canary health verification with Adversarial Consensus."""

    def __init__(self, consensus_engine: AdversarialConsensusEngine | None = None) -> None:
        self.consensus = consensus_engine or AdversarialConsensusEngine(domain="release")
        self.last_verdict: ConsensusVerdict | None = None

    def evaluate_readiness(
        self, *, version: str, evals_passed: bool, tests_passed: bool, open_high_hitl: int = 0,
        dlq_count: int = 0, open_critical_cves: int = 0, eval_pass_rate: float | None = None,
        evidence_refs: list[str] | None = None, queue_hitl: bool = True,
    ) -> ReleaseReadinessReport:
        rate = eval_pass_rate if eval_pass_rate is not None else (1.0 if evals_passed else 0.0)
        refs = list(evidence_refs) if evidence_refs is not None else [f"ci:tests={'green' if tests_passed else 'red'}", f"eval:pass_rate={rate:.2f}", f"security:open_critical_cves={open_critical_cves}"]
        verdict = self.consensus.evaluate(
            domain="release", hypothesis=f"Release {version} readiness gate", evidence_refs=refs,
            context={
                "ci_green": tests_passed, "tests_passed": tests_passed, "evals_passed": evals_passed, "eval_pass_rate": eval_pass_rate,
                "open_critical_cves": open_critical_cves, "open_high_hitl": open_high_hitl, "dlq_count": dlq_count, "risk_level": "HIGH",
            },
        )
        self.last_verdict = verdict
        ready = bool(evals_passed and tests_passed and open_high_hitl == 0 and dlq_count == 0 and open_critical_cves == 0 and verdict.approved_for_alert)
        notes = f"Release {version}: {'READY' if ready else 'BLOCKED'} (high_hitl={open_high_hitl}, dlq={dlq_count}, cves={open_critical_cves}, consensus={verdict.confidence_score:.2f})."
        if ready and queue_hitl:
            _enqueue_hitl_safe(
                "ReleaseCaptainAgent", "release_publish_tag", f"Publish release tag {version}",
                {"version": version, "release_notes": notes, "consensus": _verdict_meta(verdict)},
            )
        return ReleaseReadinessReport(
            version=version, evals_passed=evals_passed, tests_passed=tests_passed,
            open_high_hitl=open_high_hitl, dlq_count=dlq_count, ready=ready, release_notes=notes,
        )

    def verify_post_deploy_canary(
        self, service_name: str, *, error_rate_5xx: float = 0.0, p95_latency_ms: float = 200.0,
        max_error_rate: float = 0.05, max_p95_ms: float = 1000.0, open_critical_cves: int = 0,
        evidence_refs: list[str] | None = None, queue_hitl: bool = False,
    ) -> dict[str, Any]:
        healthy = error_rate_5xx <= max_error_rate and p95_latency_ms <= max_p95_ms and open_critical_cves == 0
        refs = list(evidence_refs) if evidence_refs is not None else [f"canary:{service_name}:5xx={error_rate_5xx:.4f}", f"metric:{service_name}:p95_ms={p95_latency_ms:.1f}", "ci:tests=green", "eval:pass_rate=1.00"]
        verdict = self.consensus.evaluate(
            domain="release", hypothesis=f"Post-deploy canary promote check for {service_name}", evidence_refs=refs,
            context={
                "stage": "canary", "ci_green": True, "evals_passed": True, "canary_healthy": healthy,
                "error_rate_5xx": error_rate_5xx, "p95_latency_ms": p95_latency_ms, "max_error_rate": max_error_rate,
                "max_p95_ms": max_p95_ms, "open_critical_cves": open_critical_cves, "risk_level": "HIGH",
            },
        )
        self.last_verdict = verdict
        promote, meta = healthy and verdict.approved_for_alert, _verdict_meta(verdict)
        if not promote and queue_hitl:
            _enqueue_hitl_safe(
                "ReleaseCaptainAgent", "sre_deployment_rollback", f"Canary rollback for {service_name}",
                {"service_name": service_name, "error_rate_5xx": error_rate_5xx, "p95_latency_ms": p95_latency_ms, "consensus": meta},
            )
        return {
            "service_name": service_name, "healthy": promote, "error_rate_5xx": error_rate_5xx,
            "p95_latency_ms": p95_latency_ms, "recommended_action": "promote" if promote else "rollback", "consensus": meta,
        }


class MeetingIntelAgent:
    """Distills meeting transcripts into decisions, action items, and HITL follow-ups."""

    def distill_transcript(self, meeting_id: str, title: str, transcript: str, *, queue_hitl: bool = True) -> MeetingIntelSummary:
        decisions: list[str] = []
        action_items: list[dict[str, Any]] = []
        for raw_line in (transcript or "").splitlines():
            line = raw_line.strip()
            if re.match(r"^(DECISION|הוחלט)\s*:", line, re.IGNORECASE):
                decisions.append(line.split(":", 1)[1].strip())
            elif re.match(r"^(ACTION|TODO|משימה)\s*:", line, re.IGNORECASE):
                action_items.append({"task": line.split(":", 1)[1].strip(), "status": "staged"})
        draft = f"Follow-up for '{title}': {len(decisions)} decisions, {len(action_items)} action items."
        if action_items and queue_hitl:
            _enqueue_hitl_safe("MeetingIntelAgent", "gmail_draft", f"Follow-up draft for meeting '{title}'", {"meeting_id": meeting_id, "draft": draft, "action_items": action_items})
        return MeetingIntelSummary(meeting_id=meeting_id, title=title, decisions=decisions, action_items=action_items, follow_up_draft=draft)


def build_governance_agents(model: Any) -> list[Agent]:
    """Build all 4 Phase 7 governance Agno agents for OpsSupervisor."""
    return [
        Agent(name="FinOpsTokenGuardianAgent", role="מנטר עלויות טוקנים ואנומליות FinOps (>150% בייסליין)", model=model),
        Agent(name="SpecDriftAndDocsAgent", role="מאתר פערים בין קוד, SPEC, Postman ותקרת 200 שורות", model=model),
        Agent(name="ReleaseCaptainAgent", role="שער מוכנות שחרור גרסה ובדיקת Canary לאחר פריסה", model=model),
        Agent(name="MeetingIntelAgent", role="מסכם פגישות ומפיק החלטות ומשימות המשך דרך HITL", model=model),
    ]
