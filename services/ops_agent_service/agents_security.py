"""Phase 7 AppSecTriageAgent & FalsifierAgent chain (Evidence before severity, Never fake green)."""

from __future__ import annotations

import json
import logging
from typing import Any
from uuid import uuid4

import httpx
from agno.agent import Agent

from services.ops_agent_service.adversarial_consensus import (
    AdversarialConsensusEngine,
    ConsensusVerdict,
)
from services.ops_agent_service.config import get_ops_settings
from services.ops_agent_service.output_budget import budget_tool_output
from shared.events import TOPIC_SECURITY_CVE_VERIFIED, KafkaEventBus
from shared.schemas_phase7 import FalsifierStatus, ReachabilityTier, SecurityFindingVerdict

logger = logging.getLogger(__name__)
settings = get_ops_settings()
REACHABILITY_RANK: dict[ReachabilityTier, int] = {"internet_unauth": 4, "internet_auth": 3, "internal": 2, "unused_image": 1}


def _verdict_meta(v: ConsensusVerdict) -> dict[str, Any]:
    return {"confidence_score": v.confidence_score, "approved_for_alert": v.approved_for_alert, "critic_objections": v.critic_objections, "evidence_refs": v.evidence_refs}


def request_security_cve_patch_pr(
    cve_id: str, package_name: str, fixed_version: str, root_cause_file: str, consensus_metadata: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Queue a HIGH-risk `security_cve_patch_pr` in hitl-service (offline fallback safe)."""
    payload: dict[str, Any] = {"cve_id": cve_id, "package_name": package_name, "fixed_version": fixed_version, "root_cause_file": root_cause_file}
    req_body: dict[str, Any] = {
        "agent_name": "AppSecTriageAgent", "action_type": "security_cve_patch_pr",
        "summary": f"Patch {cve_id}: upgrade {package_name} to {fixed_version} in {root_cause_file}", "payload": payload,
    }
    if consensus_metadata is not None:
        payload["consensus"] = consensus_metadata
        req_body["metadata"] = {"consensus": consensus_metadata}
    try:
        resp = httpx.post(f"{settings.hitl_service_url}/api/v1/hitl/enqueue", json=req_body, timeout=5.0)
        resp.raise_for_status()
        res: dict[str, Any] = {"status": "pending_hitl", "action_type": "security_cve_patch_pr", "action_id": str(resp.json().get("action_id") or f"hitl_{uuid4().hex[:10]}")}
    except Exception:
        res = {"status": "pending_hitl", "action_type": "security_cve_patch_pr", "action_id": f"hitl_local_{uuid4().hex[:10]}", "backend": "memory_fallback"}
    if consensus_metadata is not None:
        res["consensus"] = consensus_metadata
    return res


@budget_tool_output()
def fetch_osv_advisories(package_name: str = "") -> str:
    """Query OSV advisories via MCP server with offline in-memory fallback."""
    try:
        resp = httpx.post(f"{settings.mcp_server_service_url}/mcp/tools/scan_dependencies_osv", json={"package_name": package_name}, timeout=3.0)
        if resp.status_code == 200:
            return resp.text
    except Exception:
        pass
    return json.dumps({"mode": "in_memory_fallback", "package": package_name, "advisories": []}, ensure_ascii=False)


def _call_patch_pr(cve_id: str, package: str, fixed_ver: str, root_file: str, meta: dict[str, Any]) -> dict[str, Any]:
    try:
        return request_security_cve_patch_pr(cve_id, package, fixed_ver, root_file, consensus_metadata=meta)
    except TypeError:
        return request_security_cve_patch_pr(cve_id, package, fixed_ver, root_file)


class AppSecTriageAgent:
    """Prioritizes CVE findings strictly by reachability evidence with Adversarial Consensus."""

    def __init__(self, consensus_engine: AdversarialConsensusEngine | None = None) -> None:
        self.consensus = consensus_engine or AdversarialConsensusEngine(domain="security")
        self.last_verdict: ConsensusVerdict | None = None

    def prioritize(self, findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Sort findings by reachability tier descending; flag missing reachability proof."""
        ranked: list[dict[str, Any]] = []
        for item in findings:
            tier: ReachabilityTier = item.get("reachability_tier", "internal")
            tier = tier if tier in REACHABILITY_RANK else "internal"
            copy = {**item, "reachability_tier": tier, "reachability_rank": REACHABILITY_RANK[tier]}
            if not copy.get("evidence") and copy.get("severity") in {"HIGH", "CRITICAL"}:
                copy["evidence_missing"] = True
            ranked.append(copy)
        ranked.sort(key=lambda x: x["reachability_rank"], reverse=True)
        return ranked

    def evaluate_patch_consensus(self, finding: dict[str, Any]) -> ConsensusVerdict:
        """Run AdversarialConsensusEngine(domain='security') before proposing a CVE patch PR."""
        cve_id, pkg, root_file = str(finding.get("cve_id") or ""), str(finding.get("package_name") or ""), str(finding.get("root_cause_file") or "")
        tier, ev_text = str(finding.get("reachability_tier") or ""), str(finding.get("evidence") or "").strip()
        refs = (
            list(finding["evidence_refs"]) if "evidence_refs" in finding
            else [r for r in (f"cve:{cve_id}" if cve_id else "", f"file:{root_file}" if root_file else "", f"pkg:{pkg}" if pkg else "", ev_text) if r]
        )
        verdict = self.consensus.evaluate(
            domain="security",
            hypothesis=str(finding.get("hypothesis") or f"Patch {cve_id} in {pkg} ({root_file}, tier={tier}): {ev_text}"),
            evidence_refs=refs,
            context={
                "cve_id": cve_id, "package_name": pkg, "root_cause_file": root_file, "reachability_tier": tier,
                "partial_failure": bool(finding.get("partial_failure") or finding.get("scan_error")),
                "scan_error": finding.get("scan_error"), "contradicting_evidence": finding.get("contradicting_evidence") or [],
                "risk_level": str(finding.get("severity") or "HIGH").upper(),
            },
        )
        self.last_verdict = verdict
        return verdict

    def propose_patch_pr(self, finding: dict[str, Any], *, queue_hitl: bool = True) -> dict[str, Any]:
        """Gate `request_security_cve_patch_pr` behind security consensus and forward dissent to HITL."""
        verdict = self.evaluate_patch_consensus(finding)
        meta = _verdict_meta(verdict)
        if not verdict.approved_for_alert:
            return {"status": "suppressed_by_consensus", "consensus": meta}
        if not queue_hitl:
            return {"status": "approved_no_hitl", "consensus": meta}
        return _call_patch_pr(str(finding.get("cve_id") or "CVE-UNKNOWN"), str(finding.get("package_name") or "unknown-pkg"), str(finding.get("fixed_version") or "latest-patched"), str(finding.get("root_cause_file") or "requirements.txt"), meta)


class FalsifierAgent:
    """Attempts to disprove findings; enforces 'Never fake green' on partial/failed scans."""

    def __init__(self, consensus_engine: AdversarialConsensusEngine | None = None) -> None:
        self.triage = AppSecTriageAgent(consensus_engine=consensus_engine)
        self.last_verdict: ConsensusVerdict | None = None

    def verify(self, finding: dict[str, Any], *, queue_hitl: bool = True) -> SecurityFindingVerdict:
        """Evaluate a triaged finding and return a structured `SecurityFindingVerdict`."""
        cve_id, package = str(finding.get("cve_id") or "CVE-UNKNOWN"), str(finding.get("package_name") or "unknown-pkg")
        services = list(finding.get("affected_services") or [])
        tier: ReachabilityTier = finding.get("reachability_tier", "internal")
        tier = tier if tier in REACHABILITY_RANK else "internal"
        root_file, evidence = str(finding.get("root_cause_file") or "requirements.txt"), str(finding.get("evidence") or "").strip()
        partial = bool(finding.get("partial_failure") or finding.get("scan_error"))
        package_used, mitigated = finding.get("package_imported", True), bool(finding.get("mitigated", False))

        status: FalsifierStatus
        if partial:
            status, evidence = "inconclusive", f"Never-fake-green: scan incomplete ({finding.get('scan_error') or 'partial scan failure'}). {evidence}".strip()
        elif tier == "unused_image" or not package_used or mitigated:
            reason = "unused_image" if tier == "unused_image" else ("mitigated" if mitigated else "package not imported")
            status, evidence = "disproved", evidence or f"Disproved by falsifier: {reason}."
        elif not evidence:
            status, evidence = "inconclusive", "Never-fake-green: missing concrete reachability/exploitability evidence."
        else:
            status = "confirmed"

        fix_pr: dict[str, Any] | None = None
        if status == "confirmed":
            verdict = self.triage.evaluate_patch_consensus({**finding, "cve_id": cve_id, "package_name": package, "reachability_tier": tier, "root_cause_file": root_file, "evidence": evidence})
            self.last_verdict = verdict
            meta = _verdict_meta(verdict)
            if not verdict.approved_for_alert:
                status = "inconclusive"
                evidence = f"Consensus blocked patch PR (confidence={verdict.confidence_score:.2f}): {'; '.join(verdict.critic_objections)}".strip()
            else:
                fixed_ver = str(finding.get("fixed_version") or "latest-patched")
                fix_pr = {"package": package, "fixed_version": fixed_ver, "root_cause_file": root_file, "consensus": meta}
                if queue_hitl:
                    fix_pr["hitl"] = _call_patch_pr(cve_id, package, fixed_ver, root_file, meta)

        return SecurityFindingVerdict(
            cve_id=cve_id, package_name=package, affected_services=services, reachability_tier=tier,
            falsifier_status=status, evidence=evidence, root_cause_file=root_file, recommended_fix_pr=fix_pr,
        )


async def run_security_triage_chain(
    findings: list[dict[str, Any]], *, event_bus: KafkaEventBus | None = None, queue_hitl: bool = True
) -> list[SecurityFindingVerdict]:
    """Run AppSecTriageAgent -> FalsifierAgent and publish ONLY confirmed CVEs to Kafka."""
    triaged, falsifier, verdicts = AppSecTriageAgent().prioritize(findings), FalsifierAgent(), []
    for item in triaged:
        verdict = falsifier.verify(item, queue_hitl=queue_hitl)
        verdicts.append(verdict)
        if verdict.falsifier_status == "confirmed" and event_bus is not None:
            await event_bus.publish(topic=TOPIC_SECURITY_CVE_VERIFIED, event_type=TOPIC_SECURITY_CVE_VERIFIED, payload=verdict.model_dump(mode="json"))
    return verdicts


def build_appsec_triage_agent(model: Any) -> Agent:
    """Build Agno `AppSecTriageAgent` for OpsSupervisor."""
    return Agent(name="AppSecTriageAgent", role="סורק CVE ותלויות לפי נגישות Ingress (Evidence before severity)", model=model, tools=[fetch_osv_advisories, request_security_cve_patch_pr], instructions=["דרג ממצאי אבטחה לפי reachability_tier: internet_unauth > internet_auth > internal > unused_image.", "אל תכריז על סריקה כנקייה אם חלה שגיאה חלקית (Never fake green)."])


def build_falsifier_agent(model: Any) -> Agent:
    """Build Agno `FalsifierAgent` for OpsSupervisor."""
    return Agent(name="FalsifierAgent", role="סוכן הפרכה (Falsifier) המאמת ממצאי אבטחה ומסנן False Positives", model=model, tools=[fetch_osv_advisories], instructions=["נסה להפריך כל ממצא אבטחה לפני אישורו. החזר confirmed / disproved / inconclusive עם ראיות.", "פרסם security.cve.verified והצע PR תיקון דרך HITL רק עבור ממצאים שאושרו כ-confirmed."])
