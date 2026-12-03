"""Phase 7 AppSecTriageAgent & FalsifierAgent chain (Evidence before severity, Never fake green)."""

from __future__ import annotations

import json
import logging
from typing import Any
from uuid import uuid4

import httpx
from agno.agent import Agent

from services.ops_agent_service.config import get_ops_settings
from services.ops_agent_service.output_budget import budget_tool_output
from shared.events import TOPIC_SECURITY_CVE_VERIFIED, KafkaEventBus
from shared.schemas_phase7 import FalsifierStatus, ReachabilityTier, SecurityFindingVerdict

logger = logging.getLogger(__name__)
settings = get_ops_settings()

REACHABILITY_RANK: dict[ReachabilityTier, int] = {
    "internet_unauth": 4,
    "internet_auth": 3,
    "internal": 2,
    "unused_image": 1,
}


def request_security_cve_patch_pr(
    cve_id: str, package_name: str, fixed_version: str, root_cause_file: str
) -> dict[str, Any]:
    """Queue a HIGH-risk `security_cve_patch_pr` in hitl-service (offline fallback safe)."""
    req_body = {
        "agent_name": "AppSecTriageAgent",
        "action_type": "security_cve_patch_pr",
        "summary": f"Patch {cve_id}: upgrade {package_name} to {fixed_version} in {root_cause_file}",
        "payload": {"cve_id": cve_id, "package_name": package_name, "fixed_version": fixed_version, "root_cause_file": root_cause_file},
    }
    try:
        resp = httpx.post(f"{settings.hitl_service_url}/api/v1/hitl/enqueue", json=req_body, timeout=5.0)
        resp.raise_for_status()
        action_id = str(resp.json().get("action_id") or f"hitl_{uuid4().hex[:10]}")
        return {"status": "pending_hitl", "action_type": "security_cve_patch_pr", "action_id": action_id}
    except Exception:
        return {"status": "pending_hitl", "action_type": "security_cve_patch_pr", "action_id": f"hitl_local_{uuid4().hex[:10]}", "backend": "memory_fallback"}


@budget_tool_output()
def fetch_osv_advisories(package_name: str = "") -> str:
    """Query OSV advisories via MCP server with offline in-memory fallback."""
    try:
        resp = httpx.post(
            f"{settings.mcp_server_service_url}/mcp/tools/scan_dependencies_osv",
            json={"package_name": package_name},
            timeout=3.0,
        )
        if resp.status_code == 200:
            return resp.text
    except Exception:
        pass
    return json.dumps({"mode": "in_memory_fallback", "package": package_name, "advisories": []}, ensure_ascii=False)


class AppSecTriageAgent:
    """Prioritizes CVE findings strictly by reachability evidence (Evidence before severity)."""

    def prioritize(self, findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Sort findings by reachability tier descending; flag missing reachability proof."""
        ranked: list[dict[str, Any]] = []
        for item in findings:
            tier: ReachabilityTier = item.get("reachability_tier", "internal")
            if tier not in REACHABILITY_RANK:
                tier = "internal"
            copy = dict(item)
            copy["reachability_tier"] = tier
            copy["reachability_rank"] = REACHABILITY_RANK[tier]
            if not copy.get("evidence") and copy.get("severity") in {"HIGH", "CRITICAL"}:
                copy["evidence_missing"] = True
            ranked.append(copy)
        ranked.sort(key=lambda x: x["reachability_rank"], reverse=True)
        return ranked


class FalsifierAgent:
    """Attempts to disprove findings; enforces 'Never fake green' on partial/failed scans."""

    def verify(self, finding: dict[str, Any], *, queue_hitl: bool = True) -> SecurityFindingVerdict:
        """Evaluate a triaged finding and return a structured `SecurityFindingVerdict`."""
        cve_id = str(finding.get("cve_id") or "CVE-UNKNOWN")
        package = str(finding.get("package_name") or "unknown-pkg")
        services = list(finding.get("affected_services") or [])
        tier: ReachabilityTier = finding.get("reachability_tier", "internal")
        if tier not in REACHABILITY_RANK:
            tier = "internal"
        root_file = str(finding.get("root_cause_file") or "requirements.txt")
        evidence = str(finding.get("evidence") or "").strip()
        partial_failure = bool(finding.get("partial_failure") or finding.get("scan_error"))
        package_used = finding.get("package_imported", True)
        mitigated = bool(finding.get("mitigated", False))

        status: FalsifierStatus
        if partial_failure:
            status = "inconclusive"
            err = finding.get("scan_error") or "partial scan failure"
            evidence = f"Never-fake-green: scan incomplete ({err}). {evidence}".strip()
        elif tier == "unused_image" or not package_used or mitigated:
            status = "disproved"
            reason = "unused_image" if tier == "unused_image" else ("mitigated" if mitigated else "package not imported")
            evidence = evidence or f"Disproved by falsifier: {reason}."
        elif not evidence:
            status = "inconclusive"
            evidence = "Never-fake-green: missing concrete reachability/exploitability evidence."
        else:
            status = "confirmed"

        fix_pr: dict[str, Any] | None = None
        if status == "confirmed":
            fixed_ver = str(finding.get("fixed_version") or "latest-patched")
            fix_pr = {"package": package, "fixed_version": fixed_ver, "root_cause_file": root_file}
            if queue_hitl:
                fix_pr["hitl"] = request_security_cve_patch_pr(cve_id, package, fixed_ver, root_file)

        return SecurityFindingVerdict(
            cve_id=cve_id, package_name=package, affected_services=services,
            reachability_tier=tier, falsifier_status=status, evidence=evidence,
            root_cause_file=root_file, recommended_fix_pr=fix_pr,
        )


async def run_security_triage_chain(
    findings: list[dict[str, Any]],
    *,
    event_bus: KafkaEventBus | None = None,
    queue_hitl: bool = True,
) -> list[SecurityFindingVerdict]:
    """Run AppSecTriageAgent -> FalsifierAgent and publish ONLY confirmed CVEs to Kafka."""
    triaged = AppSecTriageAgent().prioritize(findings)
    falsifier = FalsifierAgent()
    verdicts: list[SecurityFindingVerdict] = []
    for item in triaged:
        verdict = falsifier.verify(item, queue_hitl=queue_hitl)
        verdicts.append(verdict)
        if verdict.falsifier_status == "confirmed" and event_bus is not None:
            await event_bus.publish(
                topic=TOPIC_SECURITY_CVE_VERIFIED,
                event_type=TOPIC_SECURITY_CVE_VERIFIED,
                payload=verdict.model_dump(mode="json"),
            )
    return verdicts


def build_appsec_triage_agent(model: Any) -> Agent:
    """Build Agno `AppSecTriageAgent` for OpsSupervisor."""
    return Agent(
        name="AppSecTriageAgent",
        role="סורק CVE ותלויות לפי נגישות Ingress (Evidence before severity)",
        model=model,
        tools=[fetch_osv_advisories, request_security_cve_patch_pr],
        instructions=[
            "דרג ממצאי אבטחה לפי reachability_tier: internet_unauth > internet_auth > internal > unused_image.",
            "אל תכריז על סריקה כנקייה אם חלה שגיאה חלקית (Never fake green).",
        ],
    )


def build_falsifier_agent(model: Any) -> Agent:
    """Build Agno `FalsifierAgent` for OpsSupervisor."""
    return Agent(
        name="FalsifierAgent",
        role="סוכן הפרכה (Falsifier) המאמת ממצאי אבטחה ומסנן False Positives",
        model=model,
        tools=[fetch_osv_advisories],
        instructions=[
            "נסה להפריך כל ממצא אבטחה לפני אישורו. החזר confirmed / disproved / inconclusive עם ראיות.",
            "פרסם security.cve.verified והצע PR תיקון דרך HITL רק עבור ממצאים שאושרו כ-confirmed.",
        ],
    )
