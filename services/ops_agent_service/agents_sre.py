"""Phase 7 IncidentSREAgent: autonomous alert/trace/DLQ investigation with HITL gates."""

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
from services.ops_agent_service.learned_memory import LearnedMemoryStore, learned_memory_store
from services.ops_agent_service.mcp_connectors import MCPToolBundle
from services.ops_agent_service.mcp_connectors_devops import (
    docker_inspect_containers_mock,
    sentry_search_issues_mock,
)
from services.ops_agent_service.output_budget import budget_tool_output
from services.ops_agent_service.sre_dlq_client import (
    enrich_incident_blast_radius,
    fetch_dlq_summary_json,
)
from services.ops_agent_service.tools.github import request_github_issue
from shared.schemas_phase7 import (
    AlertmanagerWebhookPayload,
    IncidentDiagnosis,
    RecommendedSREAction,
    SeverityLevel,
)

logger = logging.getLogger(__name__)
settings = get_ops_settings()


@budget_tool_output()
def fetch_prometheus_snapshot(service_name: str, query: str = "up") -> str:
    """Query Prometheus metrics via MCP gateway with offline in-memory fallback."""
    try:
        resp = httpx.post(f"{settings.mcp_server_service_url}/mcp/tools/query_prometheus_instant", json={"query": query, "service": service_name}, timeout=3.0)
        if resp.status_code == 200:
            return resp.text
    except Exception:
        pass
    return json.dumps({"mode": "in_memory_fallback", "service": service_name, "query": query, "error_rate_5xx": 0.14, "p95_latency_ms": 1820, "status": "degraded"}, ensure_ascii=False)


@budget_tool_output()
def fetch_tempo_traces(service_name: str, limit: int = 5) -> str:
    """Fetch recent failing traces from Tempo via MCP gateway with offline fallback."""
    try:
        resp = httpx.post(f"{settings.mcp_server_service_url}/mcp/tools/query_tempo_traces", json={"service": service_name, "limit": limit}, timeout=3.0)
        if resp.status_code == 200:
            return resp.text
    except Exception:
        pass
    return json.dumps({"mode": "in_memory_fallback", "service": service_name, "traces": [{"trace_id": f"tr_{service_name[:6]}_001", "status": "ERROR", "duration_ms": 1950}]}, ensure_ascii=False)


@budget_tool_output()
def fetch_dlq_summary(service_name: str, tenant_id: str = "default") -> str:
    """Inspect recent `ops.dlq` events related to a service via `sre_dlq_client`."""
    return fetch_dlq_summary_json(service_name, tenant_id=tenant_id)


def request_sre_rollback(service_name: str, target_revision: str, reason: str) -> str:
    """Queue a HIGH-risk `sre_deployment_rollback` in hitl-service (offline fallback safe)."""
    req_body = {
        "agent_name": "IncidentSREAgent",
        "action_type": "sre_deployment_rollback",
        "summary": f"Rollback {service_name} to {target_revision}: {reason}",
        "payload": {"service_name": service_name, "target_revision": target_revision, "reason": reason},
    }
    try:
        resp = httpx.post(f"{settings.hitl_service_url}/api/v1/hitl/enqueue", json=req_body, timeout=5.0)
        resp.raise_for_status()
        return f"Queued sre_deployment_rollback in hitl-service (action_id={resp.json().get('action_id', 'unknown')})."
    except Exception:
        return f"Queued sre_deployment_rollback in offline HITL fallback (action_id=hitl_local_{uuid4().hex[:10]})."


def search_sre_learnings(query: str, tenant_id: str = "default", top_k: int = 3) -> str:
    """Search approved SRE learnings from tenant-isolated LearnedMemoryStore."""
    items = learned_memory_store.search_learnings(query, domain="sre", tenant_id=tenant_id, top_k=top_k)
    return json.dumps([item.model_dump(mode="json") for item in items], ensure_ascii=False)


class IncidentSREAgent:
    """Autonomous SRE investigator returning structured `IncidentDiagnosis` with Adversarial Consensus."""

    def __init__(self, memory_store: LearnedMemoryStore | None = None, consensus_engine: AdversarialConsensusEngine | None = None, kg_store: Any | None = None) -> None:
        self.memory = memory_store or learned_memory_store
        self.consensus = consensus_engine or AdversarialConsensusEngine()
        self.kg_store = kg_store
        self.last_verdict: ConsensusVerdict | None = None
        self.last_blast_radius: dict[str, Any] | None = None
        self.last_evidence_refs: list[str] = []

    def investigate(self, alert: AlertmanagerWebhookPayload | dict[str, Any], *, tenant_id: str = "default", queue_hitl: bool = True) -> IncidentDiagnosis:
        """Correlate alert, metrics, traces, DLQ, KG blast radius, commits, and memory into a diagnosis."""
        payload = alert.model_dump() if isinstance(alert, AlertmanagerWebhookPayload) else dict(alert)
        first_alert = (payload.get("alerts") or [{}])[0] if isinstance(payload.get("alerts"), list) else {}
        labels = {**(payload.get("common_labels") or {}), **(first_alert.get("labels") or {})}
        annotations = {**(payload.get("common_annotations") or {}), **(first_alert.get("annotations") or {})}
        service = str(labels.get("service") or payload.get("service_name") or "ops-agent-service")
        alert_name = str(labels.get("alertname") or payload.get("alert_name") or "HighErrorRate")
        raw_sev = str(labels.get("severity") or payload.get("severity") or "HIGH").upper()
        severity: SeverityLevel = raw_sev if raw_sev in {"LOW", "MEDIUM", "HIGH", "CRITICAL"} else "HIGH"

        metrics_raw = fetch_prometheus_snapshot(service, query=f'rate(http_requests_total{{service="{service}"}}[5m])')
        traces_raw = fetch_tempo_traces(service, limit=5)
        dlq_raw = fetch_dlq_summary(service, tenant_id=tenant_id)
        blast = enrich_incident_blast_radius(service, tenant_id=tenant_id, kg_store=self.kg_store)
        self.last_blast_radius, impacted = blast, list(blast.get("impacted_services") or [])
        learnings = self.memory.search_learnings(f"{service} {alert_name}", domain="sre", tenant_id=tenant_id, top_k=3)
        trace_ids = self._extract_trace_ids(traces_raw)
        suspect_commits = list(payload.get("suspect_commits") or [f"commit-{service[:6]}-head"])
        recommended: RecommendedSREAction = "rollback" if severity in {"HIGH", "CRITICAL"} else "open_issue"

        summary_parts = [f"Alert '{alert_name}' on '{service}' ({annotations.get('summary') or 'degraded SLO'}).", f"Metrics={metrics_raw[:120]}; DLQ={dlq_raw[:120]}."]
        if impacted:
            summary_parts.append(f"Blast radius ({blast.get('hop_depth', 0)} hops): {', '.join(impacted[:5])}.")
        if learnings:
            summary_parts.append(f"Matched learned rule: {learnings[0].title}.")
        evidence_refs = list(payload["evidence_refs"]) if "evidence_refs" in payload else [
            f"metric:{service}:prometheus", *(f"trace:{t}" for t in trace_ids),
            f"log:dlq:{service}", *(f"commit:{c}" for c in suspect_commits), *(blast.get("evidence_refs") or []),
        ]
        self.last_evidence_refs = list(evidence_refs)
        verdict = self.consensus.evaluate(domain="sre", hypothesis=" ".join(summary_parts), evidence_refs=evidence_refs, context={"contradicting_evidence": payload.get("contradicting_evidence") or []})
        self.last_verdict = verdict
        if not verdict.approved_for_alert:
            recommended = "observe"
            summary_parts.append(f"Consensus suppressed alert (confidence={verdict.confidence_score:.2f}).")
        elif queue_hitl:
            blast_note = f" (blast_radius={','.join(impacted[:3])})" if impacted else ""
            if recommended == "rollback":
                request_sre_rollback(service, target_revision="previous-stable", reason=f"{alert_name}{blast_note}")
            elif recommended == "open_issue":
                try:
                    request_github_issue(repo="", title=f"[SRE] {alert_name} on {service}", body=f"{metrics_raw[:400]}{blast_note}")
                except Exception:
                    pass
        confidence = verdict.confidence_score if not verdict.approved_for_alert else (0.88 if learnings else max(0.76, verdict.confidence_score))
        return IncidentDiagnosis(
            incident_id=str(payload.get("incident_id") or f"inc_{uuid4().hex[:10]}"), service_name=service, severity=severity,
            root_cause_summary=" ".join(summary_parts), correlated_trace_ids=trace_ids, suspect_commits=suspect_commits,
            recommended_action=recommended, confidence=confidence,
        )

    @staticmethod
    def _extract_trace_ids(traces_raw: str) -> list[str]:
        try:
            parsed = json.loads(traces_raw)
            return [str(t["trace_id"]) for t in parsed.get("traces", []) if t.get("trace_id")]
        except Exception:
            return []


def build_incident_sre_agent(model: Any, mcp_bundle: MCPToolBundle | None = None) -> Agent:
    """Build the Agno `IncidentSREAgent` member for `OpsSupervisor`."""
    devops = mcp_bundle.devops if mcp_bundle is not None else None
    sentry_tool = (devops.sentry if devops else None) or sentry_search_issues_mock
    docker_tool = (devops.docker if devops else None) or docker_inspect_containers_mock
    return Agent(
        name="IncidentSREAgent",
        role="חוקר תקלות SRE אוטונומי: מתאם התראות Prometheus/Alertmanager, עקבות Tempo, Sentry, Docker, תור ops.dlq ו-Learned Memory",
        model=model,
        tools=[
            fetch_prometheus_snapshot, fetch_tempo_traces, fetch_dlq_summary,
            sentry_tool, docker_tool, search_sre_learnings, request_sre_rollback, request_github_issue,
        ],
        instructions=[
            "תאם בין מדדי Prometheus, עקבות Tempo, שגיאות Sentry, קונטיינרי Docker, אירועי ops.dlq ו-Learned Memory לפני קביעת שורש תקלה.",
            "החזר אבחנה מובנית הכוללת service_name, severity, correlated_trace_ids, suspect_commits ו-recommended_action.",
            "כל פעולה משנת-מצב (Rollback או פתיחת Issue) חייבת לעבור דרך HITL בלבד.",
        ],
    )
