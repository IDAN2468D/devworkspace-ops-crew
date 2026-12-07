import json
import logging
from typing import Any, Literal

from agno.agent import Agent
from agno.models.google import Gemini
from agno.team import Team

from services.ops_agent_service.agents_business import build_business_agents
from services.ops_agent_service.agents_creative_sales import build_creative_sales_agents
from services.ops_agent_service.agents_finance_markets import build_finance_markets_agents
from services.ops_agent_service.agents_governance import build_governance_agents
from services.ops_agent_service.agents_lifestyle import build_lifestyle_agents
from services.ops_agent_service.agents_personal import build_personal_agents
from services.ops_agent_service.agents_security import (
    build_appsec_triage_agent,
    build_falsifier_agent,
)
from services.ops_agent_service.agents_sre import build_incident_sre_agent
from services.ops_agent_service.config import get_ops_settings
from services.ops_agent_service.mcp_connectors import MCPToolBundle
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
    search_hybrid_specs as _base_search_hybrid_specs,
)
from services.ops_agent_service.tools.canva import (
    request_canva_create_design,
    request_canva_export_design,
)
from services.ops_agent_service.tools.youtube import get_youtube_transcript

logger = logging.getLogger(__name__)
settings = get_ops_settings()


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
    raw = _base_search_hybrid_specs(query=query, project=project, top_k=top_k)
    try:
        parsed = json.loads(raw) if isinstance(raw, str) else raw
    except Exception:
        return raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False)

    if isinstance(parsed, dict) and (
        parsed.get("confidence") == "low" or parsed.get("fallback_recommended") is True
    ):
        fallback_result = run_crag_fallback(query=query, search_payload=parsed)
        return json.dumps(fallback_result, ensure_ascii=False)
    return raw if isinstance(raw, str) else json.dumps(parsed, ensure_ascii=False)


search_hybrid_specs_crag = search_hybrid_specs


TeamModeOption = Literal["coordinate", "route", "tasks"]

_MULTI_AGENT_KEYWORDS = (
    "morning brief",
    "בריף בוקר",
    "release gate",
    "post-incident",
    "full scan",
    "סריקה רוחבית",
    "workflow",
    "multi-agent",
)


def select_team_mode(prompt: str) -> Literal["route", "tasks"]:
    """Choose Agno 2.5+ Team mode: 'route' for single-domain, 'tasks' for multi-agent workflows."""
    lowered = (prompt or "").lower()
    if any(kw in lowered for kw in _MULTI_AGENT_KEYWORDS):
        return "tasks"
    return "route"


def _resolve_agent_model_ids(primary_override: str | None = None) -> tuple[str, list[str]]:
    """Return (supervisor_model_id, worker_model_ids) pinned to the configured model."""
    model_id = (primary_override or settings.gemini_model_id or "gemini-3.5-flash-lite").strip()
    return model_id, [model_id]


def build_ops_supervisor(
    mcp_bundle: MCPToolBundle,
    supervisor_model_override: str | None = None,
    *,
    mode: TeamModeOption | None = None,
    include_phase7_agents: bool | None = None,
    include_phase8_agents: bool | None = None,
    include_phase9_agents: bool | None = None,
) -> Team:
    api_key = settings.google_api_key or None
    supervisor_model_id, _ = _resolve_agent_model_ids(supervisor_model_override)

    def _make_model() -> Gemini:
        return Gemini(
            id=supervisor_model_id,
            api_key=api_key,
            retries=3,
            delay_between_retries=5,
            exponential_backoff=True,
        )

    supervisor_model = _make_model()

    def _worker_model(_index: int) -> Gemini:
        return _make_model()

    gmail_tools: list[Any] = [mcp_bundle.gmail] if mcp_bundle.gmail else [fetch_unread_emails_mock]
    gmail_tools.extend([request_gmail_draft, request_gmail_send])

    drive_tools: list[Any] = [mcp_bundle.drive] if mcp_bundle.drive else [list_drive_inbox_mock]
    drive_tools.extend(
        [
            search_hybrid_specs,
            search_project_specs_rag,
            search_specs_elasticsearch,
            index_doc_to_rag,
            request_drive_organize,
            request_drive_upload_pdf,
        ]
    )

    calendar_tools: list[Any] = (
        [mcp_bundle.calendar] if mcp_bundle.calendar else [list_upcoming_calendar_events_mock]
    )
    calendar_tools.append(request_calendar_event)

    github_tools: list[Any] = [mcp_bundle.github] if mcp_bundle.github else [list_open_github_items_mock]
    github_tools.append(request_github_issue)

    gmail_agent = Agent(
        name="GmailTriageAgent",
        role="סורק מיילים שלא נקראו, מסווג דחיפות ומפקיד טיוטות תגובה ב-hitl-service",
        model=_worker_model(0),
        tools=gmail_tools,
        instructions=[
            "סווג מיילים לפי דחיפות (ראיונות עבודה, תקלות CI/CD, משימות).",
            "לעולם אל תמציא כתובת מייל פיקטיבית (כמו owner@example.com או example.com). אם לא צוינה כתובת נמען — אל תפקיד טיוטה לכתובת מומצאת, אלא בקש מהמשתמש כתובת מייל אמיתית.",
            "כאשר מציגים קישור למייל ב-Gmail, השתמש תמיד בקישור הדפדפן https://mail.google.com/mail/u/0/#inbox/<message_id> ולעולם אל תציג כתובות API של gmail.googleapis.com.",
            "למיילים שדורשים תגובה, השתמש ב-request_gmail_draft להפקדת טיוטה.",
            "אם המשתמש מבקש לשלוח מייל או להכין טיוטה לפי שם פרטי בלבד ללא כתובת מייל, בדוק קודם במיילים האחרונים אם קיימת כתובת אמיתית. אם לא נמצאה כתובת — לעולם אל תמציא כתובת פיקטיבית (כמו example.com); בקש מהמשתמש את כתובת המייל לפני הפקדת הפעולה.",
        ],
    )

    drive_agent = Agent(
        name="DriveLibrarianAgent",
        role="שולף הקשר ממסמכי SPEC דרך חיפוש היברידי (RRF), rag-service ו-search-service ומציע סידור קבצים",
        model=_worker_model(0),
        tools=drive_tools,
        instructions=[
            "העדף חיפוש היברידי דרך search_hybrid_specs, או השתמש ב-search_project_specs_rag ו-search_specs_elasticsearch.",
            "כאשר חיפוש מחזיר confidence='low' או fallback_recommended=true, אל תאלתר ואל תמציא מידע — הסתמך על תוצאות ה-Fallback של כלי MCP חיים או בקש הבהרה מהמשתמש.",
            "זהה קבצים בתיקיית Inbox והצע להעבירם דרך request_drive_organize.",
        ],
    )

    calendar_agent = Agent(
        name="GoogleCalendarAgent",
        role="בודק זמינות ביומן Google Calendar ומפקיד הצעות לזימון פגישות ב-hitl-service",
        model=_worker_model(0),
        tools=calendar_tools,
        instructions=[
            "בדוק אירועים קרובים וחלונות פנויים ביומן Google Calendar לפני הצעת מועד.",
            "כאשר זוהתה בקשה לפגישה או ראיון עבודה, הפעל את request_calendar_event.",
            "אם המשתמש מבקש לזמן פגישה לפי שם פרטי בלבד ללא כתובת מייל, לעולם אל תמציא כתובת פיקטיבית (כמו example.com); בקש מהמשתמש את כתובת המייל לפני הפקדת הפעולה.",
        ],
    )

    github_agent = Agent(
        name="GitHubDevOpsAgent",
        role="מנטר PRs, Issues וכישלונות CI ומציע פתיחת Issues ב-hitl-service",
        model=_worker_model(1),
        tools=github_tools,
        instructions=[
            f"מאגר ברירת המחדל ב-GitHub הוא '{settings.github_default_repo}' — השתמש בו כאשר לא צוין owner/repo מפורש.",
            "בדוק PRs פתוחים, Issues וכישלונות CI.",
            "אם זיהית תקלה שאין לה Issue פתוח, הפעל את request_github_issue.",
        ],
    )

    code_review_agent = Agent(
        name="CodeReviewAgent",
        role="סוקר Pull Requests מול מסמכי SPEC ומציע הערות ביקורת קוד מובנות דרך hitl-service",
        model=_worker_model(1),
        tools=[
            get_github_pr_diff,
            search_hybrid_specs,
            search_project_specs_rag,
            request_github_pr_review,
        ],
        instructions=[
            "שלוף את ה-diff של ה-Pull Request באמצעות get_github_pr_diff.",
            "השווה את השינויים בקוד למסמכי ה-SPEC והארכיטקטורה באמצעות search_hybrid_specs ו-search_project_specs_rag.",
            "אם חיפוש SPEC מחזיר confidence='low' או fallback_recommended=true, ציין שהמידע חסר והפעל כלי MCP חיים או בקש הבהרה במקום לנחש.",
            "אתר באגים, חריגות ממסמכי SPEC, סיכוני אבטחה או עקיפת HITL.",
            "הצע ביקורת קוד מובנית (APPROVE / REQUEST_CHANGES / COMMENT) באמצעות request_github_pr_review.",
        ],
    )

    resolved_mode: TeamModeOption = mode if mode in ("coordinate", "route", "tasks") else "coordinate"
    enable_p7 = include_phase7_agents if include_phase7_agents is not None else (mode in ("route", "tasks"))
    enable_p8 = include_phase8_agents if include_phase8_agents is not None else (mode in ("route", "tasks"))
    enable_p9 = include_phase9_agents if include_phase9_agents is not None else (mode == "tasks")
    members: list[Agent] = [gmail_agent, drive_agent, calendar_agent, github_agent, code_review_agent]
    if enable_p7:
        members.extend(
            [
                build_incident_sre_agent(_worker_model(1)),
                build_appsec_triage_agent(_worker_model(1)),
                build_falsifier_agent(_worker_model(1)),
                *build_governance_agents(_worker_model(1)),
            ]
        )
    if enable_p8:
        members.extend(
            [
                *build_personal_agents(_worker_model(1), mcp_bundle),
                *build_business_agents(_worker_model(1), mcp_bundle),
                *build_creative_sales_agents(_worker_model(1), mcp_bundle),
                *build_lifestyle_agents(_worker_model(1), mcp_bundle),
            ]
        )
    if enable_p9:
        members.extend(build_finance_markets_agents(_worker_model(1), mcp_bundle))

    return Team(
        name="OpsSupervisor",
        mode=resolved_mode,
        model=supervisor_model,
        members=members,
        instructions=[
            "אתה המתזמר של DevWorkspace Ops Crew.",
            "הפעל אך ורק את הסוכנים הרלוונטיים ישירות לבקשת המשתמש (אל תפעיל סוכנים שאינם נדרשים למשימה הנוכחית).",
            "רק כאשר התבקש בריף בוקר או סריקה רוחבית מלאה, שלב בין Gmail, Calendar, Drive ו-GitHub.",
            "אם המשתמש מבקש לשלוח מייל או לזמן פגישה לפי שם פרטי בלבד ללא כתובת מייל, בדוק קודם במיילים האחרונים אם קיימת כתובת אמיתית. אם לא נמצאה כתובת — לעולם אל תמציא כתובת פיקטיבית (כמו example.com); בקש מהמשתמש את כתובת המייל לפני הפקדת הפעולה.",
            "אחד את הממצאים לתשובה ברורה ותמציתית בעברית.",
            "כאשר מציגים קישור למייל ב-Gmail, השתמש תמיד בקישור הדפדפן https://mail.google.com/mail/u/0/#inbox/<message_id> ולעולם אל תציג כתובות API של gmail.googleapis.com.",
            "אם פעולות כתיבה בוצעו אוטומטית (Auto-executed), ציין שהן כבר בוצעו בפועל; אם הן בתור HITL, ציין שהן ממתינות לאישור.",
        ],
        markdown=True,
    )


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


def build_fast_ops_agent(mcp_bundle: MCPToolBundle) -> Agent:
    """Build a single unified low-RPM OpsAgent holding all workspace tools directly.

    Used in hybrid mode for Telegram & Telegram-scheduled tasks to cut Gemini RPM usage
    by ~70% (2-4 requests per task instead of 12-16) while preserving full tool capabilities.
    """
    api_key = settings.google_api_key or None
    model_id, _ = _resolve_agent_model_ids()
    model = Gemini(
        id=model_id,
        api_key=api_key,
        retries=3,
        delay_between_retries=5,
        exponential_backoff=True,
    )

    tools: list[Any] = [
        mcp_bundle.gmail if mcp_bundle.gmail else fetch_unread_emails_mock,
        request_gmail_draft,
        request_gmail_send,
        mcp_bundle.drive if mcp_bundle.drive else list_drive_inbox_mock,
        search_hybrid_specs,
        search_project_specs_rag,
        search_specs_elasticsearch,
        index_doc_to_rag,
        request_drive_organize,
        request_drive_upload_pdf,
        mcp_bundle.calendar if mcp_bundle.calendar else list_upcoming_calendar_events_mock,
        request_calendar_event,
        mcp_bundle.github if mcp_bundle.github else list_open_github_items_mock,
        get_github_pr_diff,
        request_github_issue,
        request_github_pr_review,
        request_canva_create_design,
        request_canva_export_design,
        get_youtube_transcript,
    ]
    for extra in (
        mcp_bundle.jira,
        mcp_bundle.postgres,
        mcp_bundle.lifeops.notion,
        mcp_bundle.lifeops.slack,
        mcp_bundle.lifeops.todoist,
        mcp_bundle.lifestyle.canva,
        mcp_bundle.lifestyle.weather,
        mcp_bundle.lifestyle.spotify,
        mcp_bundle.lifestyle.airbnb,
        mcp_bundle.finance.tiingo,
        mcp_bundle.finance.coupler,
    ):
        if extra is not None:
            for fn in getattr(extra, "functions", {}).values():
                _sanitize_gemini_schema(getattr(fn, "parameters", None))
            tools.append(extra)

    return Agent(
        name="FastOpsAgent",
        role="סוכן אחוד מהיר לניהול Gmail, Google Calendar, Google Drive, GitHub, Jira, PostgreSQL, Todoist, Canva, Weather, Notion, Slack, YouTube, Airbnb, Spotify ו-Tiingo (מניות, קריפטו ומט\"ח)",
        model=model,
        tools=tools,
        instructions=[
            "אתה העוזר האישי המהיר של DevWorkspace Ops Crew הפועל ישירות מול המשתמש בטלגרם.",
            "הפעל אך ורק את הכלים הרלוונטיים לבקשת המשתמש (אפשר להפעיל כמה כלים במקביל באותו סיבוב כדי לחסוך זמן ובקשות).",
            f"מאגר ברירת המחדל ב-GitHub הוא '{settings.github_default_repo}' — השתמש בו כאשר לא צוין owner/repo.",
            "אם המשתמש מבקש לשלוח מייל או לזמן פגישה לפי שם פרטי בלבד ללא כתובת מייל, בדוק קודם במיילים האחרונים אם קיימת כתובת אמיתית. אם לא נמצאה כתובת — לעולם אל תמציא כתובת פיקטיבית (כמו example.com); בקש מהמשתמש את כתובת המייל לפני הפקדת הפעולה.",
            "בכל פעולת כתיבה (טיוטת מייל, קביעת פגישה ביומן, העברת קובץ או העלאת דוח PDF לדרייב עם request_drive_upload_pdf, פתיחת Issue או ביקורת PR) השתמש בכלי ה-request_* המתאים.",
            "כאשר מציגים קישור למייל ב-Gmail, השתמש תמיד בקישור הדפדפן https://mail.google.com/mail/u/0/#inbox/<message_id> ולעולם אל תציג כתובות API של gmail.googleapis.com.",
            "כאשר חיפוש היברידי מחזיר confidence='low' או fallback_recommended=true, אל תאלתר ואל תמציא תשובה — השתמש בתוצאות ה-Fallback של כלי MCP חיים או בקש הבהרה מהמשתמש.",
            "בכל בקשת פלייליסט, שיר או מוזיקה, החזר תמיד קישורי YouTube חינמיים כברירת מחדל (והשתמש ב-Spotify רק אם המשתמש ביקש Spotify במפורש).",
            "כאשר המשתמש מבקש ליצור עיצוב חדש ב-Canva או לייצא עיצוב קיים ל-PDF/PNG/JPG/PPTX, השתמש תמיד ב-request_canva_create_design או request_canva_export_design כדי לשלוח כרטיס אישור (HITL Approve/Reject) לטלגרם.",
            f"בבקשות מזג אוויר/איכות אוויר (Tomorrow.io MCP), המר תמיד שם עיר ל-latitude/longitude עם units='metric'; אם לא צוינה עיר השתמש בברירת המחדל ראשון לציון ({settings.default_weather_city}: {settings.default_weather_lat:.4f}, {settings.default_weather_lng:.4f}), והדגש בראש ההודעה בעברית התראות פעולה (גשם >= 40%, עומס חום/קור, AQI חריג, אבקנים).",
            "ענה תמיד בעברית ברורה ותמציתית. אם הפעולות בוצעו אוטומטית (Auto-executed), ציין בבירור שהן כבר בוצעו בפועל.",
        ],
        markdown=True,
    )
