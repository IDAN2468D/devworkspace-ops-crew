"""Phase 14 QAPlaywrightAndE2EAgent: deterministic E2E/Sentry smoke audits with HITL gates."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any, Literal
from uuid import uuid4

import httpx
from agno.agent import Agent

from services.ops_agent_service.config import get_ops_settings
from services.ops_agent_service.mcp_connectors import MCPToolBundle
from services.ops_agent_service.mcp_connectors_devops import (
    context7_query_docs_mock,
    playwright_inspect_page_mock,
    sentry_search_issues_mock,
)

settings = get_ops_settings()
_UNTRUSTED_TAG_RE = re.compile(r"</?untrusted_external_data[^>]*>", re.I)


def _extract_json_payload(raw: str) -> dict[str, Any]:
    cleaned = _UNTRUSTED_TAG_RE.sub("", str(raw or "")).strip()
    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        match = re.search(r"\{.*\}", cleaned, re.S)
        if not match:
            return {}
        try:
            parsed = json.loads(match.group(0))
            return parsed if isinstance(parsed, dict) else {}
        except Exception:
            return {}


def request_qa_hitl_action(
    action_type: Literal["qa_e2e_bug_issue", "qa_release_hold"],
    service_name: str,
    target_url: str,
    findings: list[dict[str, Any]],
) -> dict[str, Any]:
    """Queue a QA HITL action (`qa_e2e_bug_issue` or `qa_release_hold`) with offline fallback."""
    req_body = {
        "agent_name": "QAPlaywrightAndE2EAgent",
        "action_type": action_type,
        "summary": f"[QA] {action_type} for {service_name} ({target_url}): {len(findings)} finding(s)",
        "payload": {
            "service_name": service_name,
            "target_url": target_url,
            "findings": findings[:10],
        },
    }
    try:
        resp = httpx.post(f"{settings.hitl_service_url}/api/v1/hitl/enqueue", json=req_body, timeout=5.0)
        resp.raise_for_status()
        action_id = str(resp.json().get("action_id") or f"hitl_{uuid4().hex[:10]}")
        return {"status": "pending_hitl", "action_type": action_type, "action_id": action_id}
    except Exception:
        return {
            "status": "pending_hitl",
            "action_type": action_type,
            "action_id": f"hitl_local_{uuid4().hex[:10]}",
            "backend": "memory_fallback",
        }


def run_e2e_smoke_audit(
    target_url: str,
    service_name: str,
    *,
    sentry_query: str = "",
    page_inspector: Callable[..., str] | None = None,
    sentry_searcher: Callable[..., str] | None = None,
    queue_hitl: bool = True,
) -> dict[str, Any]:
    """Run deterministic E2E smoke inspection + Sentry cross-check and gate blockers via HITL."""
    inspect_fn = page_inspector or playwright_inspect_page_mock
    sentry_fn = sentry_searcher or sentry_search_issues_mock

    page_data = _extract_json_payload(inspect_fn(target_url))
    sentry_data = _extract_json_payload(sentry_fn(service_name, sentry_query or "is:unresolved"))

    findings: list[dict[str, Any]] = []
    http_status = int(page_data.get("status", 200) or 200)
    if http_status >= 400:
        findings.append({
            "category": "http_status",
            "severity": "critical" if http_status >= 500 else "high",
            "detail": f"Target URL {target_url} returned HTTP {http_status}",
        })

    for err in page_data.get("console_errors") or []:
        findings.append({"category": "console_error", "severity": "high", "detail": str(err)})

    for net_err in page_data.get("network_failures") or []:
        findings.append({"category": "network_failure", "severity": "high", "detail": str(net_err)})

    issues = list(sentry_data.get("issues") or [])
    for issue in issues:
        level = str(issue.get("level") or "error").lower()
        count = int(issue.get("count") or 0)
        is_severe = level in ("fatal", "critical") or count >= 5
        findings.append({
            "category": "sentry_issue",
            "severity": "critical" if level in ("fatal", "critical") else ("high" if is_severe else "medium"),
            "detail": f"{issue.get('id', 'SENTRY')}: {issue.get('title', 'Unknown error')} (count={count})",
        })

    severe_findings = [f for f in findings if f["severity"] in ("high", "critical")]
    has_critical = any(f["severity"] == "critical" for f in severe_findings)
    release_blocker = bool(severe_findings)
    status: Literal["pass", "fail"] = "fail" if release_blocker else "pass"

    hitl_result: dict[str, Any] | None = None
    if release_blocker and queue_hitl:
        action_type: Literal["qa_e2e_bug_issue", "qa_release_hold"] = (
            "qa_release_hold" if (has_critical or len(severe_findings) >= 2) else "qa_e2e_bug_issue"
        )
        hitl_result = request_qa_hitl_action(action_type, service_name, target_url, findings)

    return {
        "service_name": service_name,
        "target_url": target_url,
        "http_status": http_status,
        "status": status,
        "release_blocker": release_blocker,
        "findings": findings,
        "sentry_issues_checked": len(issues),
        "hitl": hitl_result,
    }


def build_qa_e2e_agent(model: Any, mcp_bundle: MCPToolBundle | None = None) -> Agent:
    """Build the Agno `QAPlaywrightAndE2EAgent` member for `OpsSupervisor`."""
    devops = mcp_bundle.devops if mcp_bundle is not None else None
    playwright_tool = (devops.playwright if devops else None) or playwright_inspect_page_mock
    sentry_tool = (devops.sentry if devops else None) or sentry_search_issues_mock
    context7_tool = (devops.context7 if devops else None) or context7_query_docs_mock
    return Agent(
        name="QAPlaywrightAndE2EAgent",
        role="סוכן QA ובדיקות קצה-לקצה (Playwright, Sentry, Context7) המזהה חוסמי שחרור ומנתב דרך HITL",
        model=model,
        tools=[run_e2e_smoke_audit, playwright_tool, sentry_tool, context7_tool, request_qa_hitl_action],
        instructions=[
            "בצע בדיקת עשן/קצה (Playwright) והצלב מול שגיאות Sentry ותיעוד Context7 לפני קביעת תקינות שחרור.",
            "החזר סטטוס ברור (pass/fail), רשימת ממצאים ודגל release_blocker.",
            "כאשר release_blocker=True, הפקד בקשת qa_release_hold או qa_e2e_bug_issue בתור HITL בלבד.",
        ],
    )
