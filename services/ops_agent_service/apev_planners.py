"""Phase 13 Dynamic DAG Planner & Consensus Verifier for APEVOrchestrator."""

from __future__ import annotations

import re
from typing import Any, Literal

from services.ops_agent_service.adversarial_consensus import AdversarialConsensusEngine
from services.ops_agent_service.apev_orchestrator import (
    APEVPlanStep,
    APEVVerification,
    PlannerFn,
    VerifierFn,
    _default_verifier,
)
from services.ops_agent_service.service_catalog import (
    MICROSERVICES,
    ServiceCatalog,
    service_catalog,
)

ConsensusDomain = Literal["sre", "finance", "security", "release"]

_DOMAIN_AGENT_MAP: dict[str, tuple[str, str]] = {
    "core": ("OpsSupervisor", "search_hybrid_specs"),
    "sre_security": ("IncidentSREAgent", "sre_diagnostics"),
    "governance": ("ReleaseCaptainAgent", "release_readiness_check"),
    "personal": ("PersonalLifeOpsAgent", "lifeops_workspace"),
    "business_sales": ("BusinessOpsAgent", "business_crm"),
    "lifestyle": ("LifestyleAgent", "lifestyle_tools"),
    "finance": ("FinanceMarketsAgent", "finance_markets_data"),
}

_SECURITY_RE = re.compile(
    r"\b(cve|cve-\d{4}-\d+|security|appsec|vuln\w*|exploit|owasp|sast|sbom|reachability|secret|אבטחה|פגיעות)\b", re.I
)
_RELEASE_RE = re.compile(
    r"\b(release|canary|rollback|rollout|readiness|deploy\w*|changelog|ship|ci\b|שחרור|פריסה)\b", re.I
)
_FINANCE_RE = re.compile(
    r"\b(finance|stock|market|budget|invoice|ledger|cashflow|portfolio|tiingo|profit|revenue|פיננס\w*|מניה|תקציב)\b", re.I
)
_SRE_RE = re.compile(
    r"\b(sre|incident|outage|latency|oom|crash|pod|dlq|kafka|alert|5xx|timeout|cluster|health|service|תקלה|שגיאה)\b", re.I
)
_EVIDENCE_TOKEN_RE = re.compile(
    r"(?:(?:log|metric|trace|commit|pr|alert|runbook|grafana|tiingo|sec|filing|quote|ledger|receipt|cashflow|"
    r"statement|coupler|invoice|cve|osv|sarif|sbom|ingress|pkg|file|trivy|semgrep|ci|tests?|pytest|evals?|"
    r"canary|prometheus|security|tag):[^\s,;)\]]+|https?://[^\s,;)\]]+|CVE-\d{4}-[A-Z0-9_-]{2,}|"
    r"pod/[A-Za-z0-9_.-]+|sha[:=][0-9a-fA-F]{6,40}|#[0-9]+)",
    re.I,
)
_CRITICAL_CVE_RE = re.compile(r"\b(open\s+critical\s+cve|critical\s+cve|unresolved\s+critical)\b", re.I)
_REACH_TIERS = ("internet_unauth", "internet_auth", "internal", "unused_image")


def _classify_domains_safe(prompt: str, *, max_domains: int = 2) -> list[str]:
    try:
        from services.ops_agent_service.domain_router import classify_domains

        return list(classify_domains(prompt, max_domains=max_domains)) or ["core"]
    except Exception:
        found = [
            dom
            for dom, rx in (("sre_security", _SRE_RE), ("sre_security", _SECURITY_RE), ("governance", _RELEASE_RE), ("finance", _FINANCE_RE))
            if rx.search(prompt)
        ]
        return list(dict.fromkeys(found))[:max_domains] or ["core"]


def _match_catalog_services(prompt: str) -> list[str]:
    low = (prompt or "").lower()
    return [e.service_name for e in MICROSERVICES if e.service_name in low or e.directory in low]


def _resolve_agent(domain: str, prompt: str) -> tuple[str, str]:
    if domain == "sre_security" and _SECURITY_RE.search(prompt):
        return "AppSecTriageAgent", "appsec_cve_scan"
    return _DOMAIN_AGENT_MAP.get(domain, ("OpsSupervisor", "search_hybrid_specs"))


def build_catalog_dag_planner(catalog: ServiceCatalog | None = None) -> PlannerFn:
    """Build a dynamic DAG planner backed by ServiceCatalog and domain_router."""
    active_catalog = catalog or service_catalog

    async def _plan(prompt: str, has_write: bool, feedback: str) -> list[APEVPlanStep]:
        domains = _classify_domains_safe(prompt, max_domains=2)
        services = _match_catalog_services(prompt)
        primary_agent, primary_tool = _resolve_agent(domains[0], prompt)

        if services:
            card = active_catalog.get_scorecard(services[0])
            s1_title, s1_tool = (
                f"Inspect {', '.join(services)} via ServiceCatalog ({services[0]}: {card.tier}/{card.score})",
                "service_catalog",
            )
        else:
            s1_title, s1_tool = f"Gather context for domain(s): {', '.join(domains)}", "search_hybrid_specs"

        steps = [APEVPlanStep(step_id="s1", title=s1_title, tool_hint=s1_tool, agent_name=primary_agent, depends_on=[])]
        exec_ids: list[str] = []
        if len(services) > 1:
            for idx, svc in enumerate(services, start=2):
                sid, card = f"s{idx}", active_catalog.get_scorecard(svc)
                steps.append(APEVPlanStep(
                    step_id=sid, title=f"Execute {primary_agent} on {svc} (tier={card.tier})",
                    tool_hint=primary_tool, requires_hitl=has_write, agent_name=primary_agent, depends_on=["s1"],
                ))
                exec_ids.append(sid)
        elif len(domains) > 1:
            for idx, dom in enumerate(domains, start=2):
                sid, (agent_name, tool_hint) = f"s{idx}", _resolve_agent(dom, prompt)
                steps.append(APEVPlanStep(
                    step_id=sid, title=f"Execute {dom} workflow via {agent_name}",
                    tool_hint=tool_hint, requires_hitl=has_write, agent_name=agent_name, depends_on=["s1"],
                ))
                exec_ids.append(sid)
        else:
            target = f" on {services[0]}" if services else ""
            steps.append(APEVPlanStep(
                step_id="s2", title=f"Execute requested operation{target} via {primary_agent}",
                tool_hint=primary_tool, requires_hitl=has_write, agent_name=primary_agent, depends_on=["s1"],
            ))
            exec_ids.append("s2")

        verify_deps = list(exec_ids)
        if feedback.strip():
            steps.append(APEVPlanStep(
                step_id="s_remediate", title=f"Remediate verification feedback: {feedback.strip()[:120]}",
                tool_hint="remediation_verify", requires_hitl=False, agent_name=primary_agent, depends_on=list(exec_ids),
            ))
            verify_deps = ["s_remediate"]

        steps.append(APEVPlanStep(
            step_id=f"s{len(steps) + 1}", title="Verify output completeness, safety, and consensus evidence",
            tool_hint="consensus_verify", requires_hitl=False, agent_name="ConsensusVerifier", depends_on=verify_deps,
        ))
        return steps

    return _plan


def _detect_consensus_domain(prompt: str, plan: list[APEVPlanStep], default_domain: str | None) -> ConsensusDomain | None:
    if default_domain in ("sre", "finance", "security", "release"):
        return default_domain  # type: ignore[return-value]
    for dom, rx in (("security", _SECURITY_RE), ("release", _RELEASE_RE), ("finance", _FINANCE_RE), ("sre", _SRE_RE)):
        if rx.search(prompt):
            return dom  # type: ignore[return-value]
    agents = {s.agent_name for s in plan}
    for agent, dom in (("AppSecTriageAgent", "security"), ("ReleaseCaptainAgent", "release"), ("FinanceMarketsAgent", "finance"), ("IncidentSREAgent", "sre")):
        if agent in agents:
            return dom  # type: ignore[return-value]
    return None


def _extract_evidence_and_context(output_text: str, domain: ConsensusDomain) -> tuple[list[str], dict[str, Any]]:
    text = output_text or ""
    refs = _EVIDENCE_TOKEN_RE.findall(text)
    ctx: dict[str, Any] = {}
    if domain == "release" and _CRITICAL_CVE_RE.search(text):
        ctx["open_critical_cves"] = 1
    if domain == "security":
        low = text.lower()
        for tier in _REACH_TIERS:
            if tier in low:
                ctx["reachability_tier"] = tier
                break
    return refs, ctx


def build_consensus_verifier(
    engine: AdversarialConsensusEngine | None = None, *, default_domain: ConsensusDomain | None = None
) -> VerifierFn:
    """Build an APEV VerifierFn backed by AdversarialConsensusEngine across sre/finance/security/release."""
    active_engine = engine or AdversarialConsensusEngine()

    async def _verify(prompt: str, output_text: str, plan: list[APEVPlanStep]) -> APEVVerification:
        base = await _default_verifier(prompt, output_text, plan)
        if not base.passed:
            return base
        domain = _detect_consensus_domain(prompt, plan, default_domain)
        if domain is None:
            return base
        evidence_refs, ctx = _extract_evidence_and_context(output_text, domain)
        verdict = active_engine.evaluate(domain=domain, hypothesis=output_text, evidence_refs=evidence_refs, context=ctx)
        if verdict.approved_for_alert:
            return APEVVerification(
                passed=True, confidence=verdict.confidence_score,
                feedback=f"Consensus verified ({domain}, conf={verdict.confidence_score:.2f}, refs={len(verdict.evidence_refs)})",
            )
        reasons = "; ".join(verdict.critic_objections) or f"Confidence {verdict.confidence_score:.2f} below threshold"
        return APEVVerification(
            passed=False, confidence=verdict.confidence_score, feedback=f"Consensus rejected ({domain}): {reasons}", retriable=True
        )

    return _verify
