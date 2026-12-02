from __future__ import annotations

from collections.abc import Callable
from typing import Any


def _render_spec_compliance_review(args: dict[str, Any]) -> str:
    repo = str(args["repo"]).strip()
    pr_number = str(args["pr_number"]).strip()
    return (
        f"סקור את PR #{pr_number} בריפוזיטורי {repo} מול מסמכי ה-SPEC המאונדקסים "
        "באמצעות search_workspace_hybrid ו-workspace://specs/list. "
        "בדוק התאמה לחוזי API, כללי אבטחה ו-RBAC, תקרת 200 שורות למודול, "
        "והפק רשימת פערים ותיקונים ממוקדת."
    )


def _render_incident_triage(args: dict[str, Any]) -> str:
    topic = str(args.get("topic") or "ops.dlq").strip()
    incident_id = str(args.get("incident_id") or "").strip()
    target = f" (מזהה תקלה: {incident_id})" if incident_id else ""
    return (
        f"תחקר את תקלת המערכת{target} דרך search_dlq_events ו-workspace://events/topic/{topic}. "
        "אתר את שורש התקלה, בדוק אם קיימות פעולות HITL ממתינות ב-workspace://hitl/pending, "
        "והצע פעולת תיקון בטוחה להפקדה דרך enqueue_hitl_action."
    )


def _render_morning_ops_brief(args: dict[str, Any]) -> str:
    tenant_id = str(args.get("tenant_id") or "default").strip()
    focus_project = str(args.get("focus_project") or "").strip()
    project_clause = f" עם מיקוד בפרויקט {focus_project}" if focus_project else ""
    return (
        f"הפק בריף בוקר אחוד עבור tenant '{tenant_id}'{project_clause}. "
        "רכז מיילים דחופים, פגישות יומן להיום, Pull Requests פתוחים, "
        "ופעולות HITL ממתינות מתוך workspace://hitl/pending ומדדי workspace://metrics/summary."
    )


def _prompt_spec(
    name: str,
    description: str,
    arguments: list[dict[str, Any]],
    renderer: Callable[[dict[str, Any]], str],
) -> dict[str, Any]:
    return {
        "name": name,
        "description": description,
        "arguments": arguments,
        "renderer": renderer,
    }


PROMPT_REGISTRY: dict[str, dict[str, Any]] = {
    "spec_compliance_review": _prompt_spec(
        name="spec_compliance_review",
        description="Review a GitHub PR or code change against indexed SPEC documents.",
        arguments=[
            {"name": "repo", "description": "GitHub repository (owner/name)", "required": True},
            {"name": "pr_number", "description": "Pull request number to review", "required": True},
        ],
        renderer=_render_spec_compliance_review,
    ),
    "incident_triage": _prompt_spec(
        name="incident_triage",
        description="Investigate a CI/CD failure or ops.dlq event and propose a remediation action.",
        arguments=[
            {"name": "incident_id", "description": "Incident or DLQ event identifier", "required": False},
            {"name": "topic", "description": "Kafka topic to inspect (default: ops.dlq)", "required": False},
        ],
        renderer=_render_incident_triage,
    ),
    "morning_ops_brief": _prompt_spec(
        name="morning_ops_brief",
        description="Generate a unified morning ops brief (emails, calendar, open PRs, pending HITL).",
        arguments=[
            {"name": "tenant_id", "description": "Tenant identifier (default: default)", "required": False},
            {"name": "focus_project", "description": "Optional project filter", "required": False},
        ],
        renderer=_render_morning_ops_brief,
    ),
}


def list_prompts() -> list[dict[str, Any]]:
    """Return MCP prompts/list metadata for all registered prompt templates."""
    return [
        {
            "name": entry["name"],
            "description": entry["description"],
            "arguments": entry["arguments"],
        }
        for entry in PROMPT_REGISTRY.values()
    ]


def get_prompt(name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    """Render an MCP prompt template with argument validation for prompts/get."""
    entry = PROMPT_REGISTRY.get(name)
    if not entry:
        raise LookupError(f"Unknown MCP prompt '{name}'")

    provided = arguments or {}
    missing = [
        arg["name"]
        for arg in entry["arguments"]
        if arg.get("required") and not str(provided.get(arg["name"]) or "").strip()
    ]
    if missing:
        raise ValueError(f"Missing required arguments for prompt '{name}': {', '.join(missing)}")

    rendered = entry["renderer"](provided)
    return {
        "description": entry["description"],
        "messages": [
            {
                "role": "user",
                "content": {"type": "text", "text": rendered},
            }
        ],
    }
