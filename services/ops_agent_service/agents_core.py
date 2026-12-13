"""Core workspace agents, CRAG fallback helpers, and model/schema utilities."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from typing import Any, Literal

from agno.agent import Agent
from agno.models.google import Gemini

from services.ops_agent_service.config import get_ops_settings
from services.ops_agent_service.mcp_connectors import MCPToolBundle
from services.ops_agent_service.mcp_connectors_social_product import read_linear_issues_mock
from services.ops_agent_service.tools import (
    fetch_unread_emails_mock,
    get_github_pr_diff,
    index_doc_to_rag,
    list_drive_inbox_mock,
    list_open_github_items_mock,
    list_upcoming_calendar_events_mock,
    request_calendar_event,
    request_drive_organize,
    request_drive_upload_pdf,
    request_github_issue,
    request_github_pr_review,
    request_gmail_draft,
    request_gmail_send,
    search_project_specs_rag,
    search_specs_elasticsearch,
)
from services.ops_agent_service.tools import (
    search_hybrid_specs as _base_search_hybrid_specs,  # noqa: F401
)

logger = logging.getLogger(__name__)
settings = get_ops_settings()
TeamModeOption = Literal["coordinate", "route", "tasks"]

_MULTI_AGENT_KEYWORDS = (
    "morning brief", "בריף בוקר", "release gate", "post-incident",
    "full scan", "סריקה רוחבית", "workflow", "multi-agent",
)


def run_crag_fallback(query: str, search_payload: dict[str, Any]) -> dict[str, Any]:
    """Trigger live MCP/operational tool fallback or clarification when CRAG confidence is low."""
    fallback_data: dict[str, Any] = {}
    fallback_tools_used: list[str] = []
    for tool_name, fn in (
        ("github_open_items", list_open_github_items_mock),
        ("drive_inbox", list_drive_inbox_mock),
        ("unread_emails", lambda: fetch_unread_emails_mock(limit=3)),
    ):
        try:
            raw = fn()
            fallback_data[tool_name] = json.loads(raw) if isinstance(raw, str) else raw
            fallback_tools_used.append(tool_name)
        except Exception as exc:
            logger.warning("CRAG fallback tool %s failed: %s", tool_name, exc)

    return {
        "crag_fallback_triggered": True,
        "confidence": "low",
        "fallback_recommended": True,
        "fallback_action": "live_mcp_tools" if fallback_tools_used else "request_clarification",
        "fallback_tools_used": fallback_tools_used,
        "fallback_data": fallback_data,
        "clarification_prompt": (
            f"לא נמצא מידע מבוסס מספיק במסמכי ה-SPEC עבור '{query}'. "
            "אנא ספק שם שירות, קובץ SPEC או הקשר נוסף, או בדוק את תוצאות הכלים החיים."
        ),
        "original_search": search_payload,
    }


def search_hybrid_specs(query: str, project: str | None = None, top_k: int = 5) -> str:
    """CRAG-aware hybrid search: falls back to live MCP tools or clarification on low confidence."""
    from services.ops_agent_service import agents as ops_agents

    raw = ops_agents._base_search_hybrid_specs(query=query, project=project, top_k=top_k)
    try:
        parsed = json.loads(raw) if isinstance(raw, str) else raw
    except Exception:
        return raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False)
    if isinstance(parsed, dict) and (parsed.get("confidence") == "low" or parsed.get("fallback_recommended") is True):
        return json.dumps(run_crag_fallback(query=query, search_payload=parsed), ensure_ascii=False)
    return raw if isinstance(raw, str) else json.dumps(parsed, ensure_ascii=False)


search_hybrid_specs_crag = search_hybrid_specs


def select_team_mode(prompt: str) -> Literal["route", "tasks"]:
    """Choose Agno 2.5+ Team mode: 'route' for single-domain, 'tasks' for multi-agent workflows."""
    lowered = (prompt or "").lower()
    return "tasks" if any(kw in lowered for kw in _MULTI_AGENT_KEYWORDS) else "route"


def _resolve_agent_model_ids(primary_override: str | None = None) -> tuple[str, list[str]]:
    """Return (supervisor_model_id, worker_model_ids) pinned to the configured model."""
    model_id = (primary_override or settings.gemini_model_id or "gemini-3.5-flash-lite").strip()
    return model_id, [model_id]


def _sanitize_gemini_schema(node: Any) -> None:
    """Recursively coerce non-string JSON Schema enum values to strings for google-genai."""
    if isinstance(node, dict):
        if "enum" in node and isinstance(node["enum"], list):
            if any(not isinstance(v, str) for v in node["enum"]):
                node["enum"] = [str(v) for v in node["enum"]]
                if node.get("type") in ("integer", "number", "boolean"):
                    node["type"] = "string"
        for value in node.values():
            _sanitize_gemini_schema(value)
    elif isinstance(node, list):
        for item in node:
            _sanitize_gemini_schema(item)


def build_core_agents(mcp_bundle: MCPToolBundle, make_model: Callable[[], Gemini]) -> list[Agent]:
    """Build the 5 core workspace agents (Gmail, Drive, Calendar, GitHub, CodeReview)."""
    gmail_tools: list[Any] = [mcp_bundle.gmail] if mcp_bundle.gmail else [fetch_unread_emails_mock]
    gmail_tools.extend([request_gmail_draft, request_gmail_send])
    drive_tools: list[Any] = [mcp_bundle.drive] if mcp_bundle.drive else [list_drive_inbox_mock]
    drive_tools.extend([
        search_hybrid_specs, search_project_specs_rag, search_specs_elasticsearch,
        index_doc_to_rag, request_drive_organize, request_drive_upload_pdf,
    ])
    calendar_tools: list[Any] = [mcp_bundle.calendar] if mcp_bundle.calendar else [list_upcoming_calendar_events_mock]
    calendar_tools.append(request_calendar_event)
    github_tools: list[Any] = [
        mcp_bundle.github if mcp_bundle.github else list_open_github_items_mock,
        mcp_bundle.social_product.linear or read_linear_issues_mock,
        request_github_issue,
    ]

    return [
        Agent(
            name="GmailTriageAgent",
            role="סורק מיילים, מסווג דחיפות, כותב מיילים וטיוטות חדשות (כולל תיאורי משרה, פניות ותגובות) ושומר טיוטות ב-Gmail דרך hitl-service",
            model=make_model(),
            tools=gmail_tools,
            instructions=[
                "סווג מיילים לפי דחיפות (ראיונות עבודה, תקלות CI/CD, משימות).",
                "אתה אחראי גם על כתיבת מיילים וטיוטות חדשות מאפס (כגון תיאורי משרה, מכתבים, פניות ומסמכים) וגם על טיוטות תגובה למיילים קיימים, באמצעות request_gmail_draft.",
                "לעולם אל תמציא כתובת מייל פיקטיבית (כמו owner@example.com או example.com). בעת יצירת טיוטה עם request_gmail_draft: אם יש נמען אמיתי (מהמשתמש או מהמיילים) העבר אותו ב-to; אם לא צוין נמען, העבר to='' ושמור את הטיוטה ללא נמען. בעת שליחת מייל (request_gmail_send) חובה כתובת נמען אמיתית.",
                "כאשר מציגים קישור למייל ב-Gmail, השתמש תמיד בקישור הדפדפן https://mail.google.com/mail/u/0/#inbox/<message_id> ולעולם אל תציג כתובות API של gmail.googleapis.com.",
                "ליצירת טיוטה ב-Gmail (חדשה או תגובה), השתמש תמיד ב-request_gmail_draft.",
            ],
        ),
        Agent(
            name="DriveLibrarianAgent",
            role="שולף הקשר ממסמכי SPEC דרך חיפוש היברידי (RRF), rag-service ו-search-service ומציע סידור קבצים",
            model=make_model(),
            tools=drive_tools,
            instructions=[
                "העדף חיפוש היברידי דרך search_hybrid_specs, או השתמש ב-search_project_specs_rag ו-search_specs_elasticsearch.",
                "כאשר חיפוש מחזיר confidence='low' או fallback_recommended=true, אל תאלתר ואל תמציא מידע — הסתמך על תוצאות ה-Fallback של כלי MCP חיים או בקש הבהרה מהמשתמש.",
                "זהה קבצים בתיקיית Inbox והצע להעבירם דרך request_drive_organize.",
            ],
        ),
        Agent(
            name="GoogleCalendarAgent",
            role="בודק זמינות ביומן Google Calendar ומפקיד הצעות לזימון פגישות ב-hitl-service",
            model=make_model(),
            tools=calendar_tools,
            instructions=[
                "בדוק אירועים קרובים וחלונות פנויים ביומן Google Calendar לפני הצעת מועד.",
                "כאשר זוהתה בקשה לפגישה או ראיון עבודה, הפעל את request_calendar_event.",
                "אם המשתמש מבקש לזמן פגישה לפי שם פרטי בלבד ללא כתובת מייל, לעולם אל תמציא כתובת פיקטיבית (כמו example.com); בקש מהמשתמש את כתובת המייל לפני הפקדת הפעולה.",
            ],
        ),
        Agent(
            name="GitHubDevOpsAgent",
            role="מנטר PRs, Issues וכישלונות CI ומציע פתיחת Issues ב-hitl-service",
            model=make_model(),
            tools=github_tools,
            instructions=[
                f"מאגר ברירת המחדל ב-GitHub הוא '{settings.github_default_repo}' — השתמש בו כאשר לא צוין owner/repo מפורש.",
                "בדוק PRs פתוחים, Issues וכישלונות CI.",
                "אם זיהית תקלה שאין לה Issue פתוח, הפעל את request_github_issue.",
            ],
        ),
        Agent(
            name="CodeReviewAgent",
            role="סוקר Pull Requests מול מסמכי SPEC ומציע הערות ביקורת קוד מובנות דרך hitl-service",
            model=make_model(),
            tools=[get_github_pr_diff, search_hybrid_specs, search_project_specs_rag, request_github_pr_review],
            instructions=[
                "שלוף את ה-diff של ה-Pull Request באמצעות get_github_pr_diff.",
                "השווה את השינויים בקוד למסמכי ה-SPEC והארכיטקטורה באמצעות search_hybrid_specs ו-search_project_specs_rag.",
                "אם חיפוש SPEC מחזיר confidence='low' או fallback_recommended=true, ציין שהמידע חסר והפעל כלי MCP חיים או בקש הבהרה במקום לנחש.",
                "אתר באגים, חריגות ממסמכי SPEC, סיכוני אבטחה או עקיפת HITL.",
                "הצע ביקורת קוד מובנית (APPROVE / REQUEST_CHANGES / COMMENT) באמצעות request_github_pr_review.",
            ],
        ),
    ]
