"""Phase 14 EvalAndPromptQualityAgent: analyzes rejected/edited HITL actions and queues HITL proposals."""

from __future__ import annotations

import json
import logging
from collections import defaultdict
from typing import Any
from uuid import uuid4

import httpx
from agno.agent import Agent

from services.ops_agent_service.config import get_ops_settings
from services.ops_agent_service.output_budget import budget_tool_output

logger = logging.getLogger(__name__)
DEFAULT_TIMEOUT_SECONDS = 3.0
PROPOSAL_ACTION_TYPE = "eval_prompt_improvement_proposal"

_FALLBACK_ACTIONS: list[dict[str, Any]] = [
    {"action_id": "hitl_fb_001", "agent_name": "PRReviewAgent", "action_type": "github_pr_review", "status": "rejected", "decision": "rejected", "decision_note": "Keep review comments concise, evidence-based, and in Hebrew"},
    {"action_id": "hitl_fb_002", "agent_name": "PRReviewAgent", "action_type": "github_pr_review", "status": "approved", "decision": "approved", "edited": True, "decision_note": "Cite exact file and line numbers before suggesting refactor"},
    {"action_id": "hitl_fb_003", "agent_name": "IncidentSREAgent", "action_type": "sre_deployment_rollback", "status": "rejected", "decision": "rejected", "decision_note": "Verify blast radius and Tempo trace evidence before rollback"},
]


def _resolve_hitl_url(hitl_service_url: str | None = None) -> str:
    return (hitl_service_url or get_ops_settings().hitl_service_url).rstrip("/")


def _is_feedback_action(action: dict[str, Any]) -> bool:
    status = str(action.get("status") or "").strip().lower()
    decision = str(action.get("decision") or "").strip().lower()
    return status in {"rejected", "edited"} or decision in {"rejected", "edited"} or bool(action.get("edited"))


def _fetch_hitl_feedback_actions(
    *,
    lookback_hours: int = 24,
    tenant_id: str = "default",
    hitl_service_url: str | None = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> tuple[list[dict[str, Any]], str]:
    url = f"{_resolve_hitl_url(hitl_service_url)}/api/v1/hitl/actions"
    try:
        resp = httpx.get(
            url,
            params={"lookback_hours": max(1, int(lookback_hours))},
            headers={"X-Tenant-ID": tenant_id},
            timeout=timeout,
        )
        if resp.status_code == 200:
            body = resp.json()
            raw = body if isinstance(body, list) else (body.get("actions") if isinstance(body, dict) else [])
            if isinstance(raw, list):
                filtered = [a for a in raw if isinstance(a, dict) and _is_feedback_action(a)]
                return filtered, "hitl_service"
    except Exception as exc:
        logger.debug("hitl_service feedback fetch unavailable (%s); using in_memory_fallback", exc)
    return [dict(item) for item in _FALLBACK_ACTIONS], "in_memory_fallback"


def _submit_proposal_hitl(
    proposal: dict[str, Any],
    *,
    tenant_id: str = "default",
    hitl_service_url: str | None = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    req_body = {
        "agent_name": "EvalAndPromptQualityAgent",
        "action_type": PROPOSAL_ACTION_TYPE,
        "summary": f"Prompt/Policy proposal for {proposal['agent_name']} ({proposal['action_type']})",
        "payload": {"risk_level": "MEDIUM", "tenant_id": tenant_id, "auto_applied": False, "proposal": proposal},
    }
    backend = "hitl_service"
    try:
        resp = httpx.post(
            f"{_resolve_hitl_url(hitl_service_url)}/api/v1/hitl/enqueue",
            json=req_body,
            headers={"X-Tenant-ID": tenant_id},
            timeout=timeout,
        )
        resp.raise_for_status()
        action_id = str(resp.json().get("action_id") or f"hitl_{uuid4().hex[:10]}")
    except Exception:
        action_id = f"hitl_local_{uuid4().hex[:10]}"
        backend = "in_memory_fallback"
    return {
        "status": "pending_hitl", "action_type": PROPOSAL_ACTION_TYPE,
        "risk_level": "MEDIUM", "action_id": action_id, "backend": backend,
    }


def analyze_hitl_feedback_loop(
    actions: list[dict[str, Any]] | None = None,
    *,
    lookback_hours: int = 24,
    tenant_id: str = "default",
    hitl_service_url: str | None = None,
    submit_hitl: bool = True,
) -> dict[str, Any]:
    """Cluster rejected/edited HITL actions and queue HITL-gated improvement proposals (never auto-edits)."""
    if actions is None:
        feedback_items, mode = _fetch_hitl_feedback_actions(
            lookback_hours=lookback_hours, tenant_id=tenant_id, hitl_service_url=hitl_service_url
        )
    else:
        feedback_items = [a for a in actions if isinstance(a, dict) and _is_feedback_action(a)]
        mode = "provided"

    grouped: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for item in feedback_items:
        agent = str(item.get("agent_name") or "UnknownAgent").strip() or "UnknownAgent"
        act_type = str(item.get("action_type") or "unknown_action").strip() or "unknown_action"
        grouped[(agent, act_type)].append(item)

    clusters: list[dict[str, Any]] = []
    proposals: list[dict[str, Any]] = []
    hitl_action_ids: list[str] = []

    for (agent_name, action_type), items in sorted(grouped.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        notes = [str(i.get("decision_note") or "").strip() for i in items if str(i.get("decision_note") or "").strip()]
        top_guidance = "; ".join(notes[:3]) if notes else f"Enforce stricter pre-checks before {action_type}"
        clusters.append(
            {"agent_name": agent_name, "action_type": action_type, "count": len(items), "sample_notes": notes[:3]}
        )
        proposal: dict[str, Any] = {
            "agent_name": agent_name,
            "action_type": action_type,
            "occurrence_count": len(items),
            "prompt_patch": f"Add rule to {agent_name}: {top_guidance}.",
            "policy_rule_suggestion": f"Require verified evidence & operator checklist before queuing '{action_type}'.",
            "eval_regression_case": {
                "id": f"eval_reg_{agent_name.lower()}_{action_type.lower()}",
                "agent_name": agent_name,
                "action_type": action_type,
                "expected_behavior": top_guidance,
            },
            "auto_applied": False,
        }
        if submit_hitl:
            submission = _submit_proposal_hitl(proposal, tenant_id=tenant_id, hitl_service_url=hitl_service_url)
            proposal["hitl_submission"] = submission
            hitl_action_ids.append(submission["action_id"])
        proposals.append(proposal)

    return {
        "mode": mode,
        "tenant_id": tenant_id,
        "lookback_hours": max(1, int(lookback_hours)),
        "analyzed_actions_count": len(feedback_items),
        "clusters": clusters,
        "proposals": proposals,
        "hitl_action_ids": hitl_action_ids,
        "auto_applied": False,
    }


@budget_tool_output()
def analyze_hitl_feedback_tool(lookback_hours: int = 24, tenant_id: str = "default") -> str:
    """Tool wrapper returning JSON feedback analysis and HITL-queued improvement proposals."""
    return json.dumps(
        analyze_hitl_feedback_loop(lookback_hours=lookback_hours, tenant_id=tenant_id),
        ensure_ascii=False,
    )


def build_eval_quality_agent(model: Any) -> Agent:
    """Build the Agno `EvalAndPromptQualityAgent` (proposals are strictly HITL-gated)."""
    return Agent(
        name="EvalAndPromptQualityAgent",
        role="מנתח איכות פרומפטים ו-Eval: מקבץ דחיות/עריכות HITL ומציע שיפורי פרומפט, מדיניות ו-Eval דרך HITL בלבד",
        model=model,
        tools=[analyze_hitl_feedback_tool],
        instructions=[
            "נתח פעולות HITL שנדחו או נערכו, קבץ דפוסי שגיאה חוזרים לפי agent_name ו-action_type.",
            "הצע prompt_patch, policy_rule_suggestion ו-eval_regression_case והעבר כל הצעה ל-HITL (eval_prompt_improvement_proposal).",
            "לעולם אל תערוך פרומפטים או קוד באופן אוטומטי ללא אישור אנושי מפורש.",
        ],
    )
