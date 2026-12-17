import logging
from typing import Any

from agno.agent import Agent
from agno.models.google import Gemini
from agno.team import Team

from services.ops_agent_service.agents_business import build_business_agents
from services.ops_agent_service.agents_core import (  # noqa: F401
    TeamModeOption,
    _base_search_hybrid_specs,
    _resolve_agent_model_ids,
    _sanitize_gemini_schema,
    build_core_agents,
    run_crag_fallback,
    search_hybrid_specs,
    search_hybrid_specs_crag,
    select_team_mode,
)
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
from services.ops_agent_service.domain_router import build_domain_members, classify_domains
from services.ops_agent_service.mcp_connectors import MCPToolBundle
from services.ops_agent_service.tool_router import select_relevant_tools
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
from services.ops_agent_service.tools.canva import (
    request_canva_create_design,
    request_canva_export_design,
)
from services.ops_agent_service.tools.youtube import get_youtube_transcript

logger = logging.getLogger(__name__)
settings = get_ops_settings()


def build_ops_supervisor(
    mcp_bundle: MCPToolBundle,
    supervisor_model_override: str | None = None,
    *,
    mode: TeamModeOption | None = None,
    include_phase7_agents: bool | None = None,
    include_phase8_agents: bool | None = None,
    include_phase9_agents: bool | None = None,
    prompt: str | None = None,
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

    resolved_mode: TeamModeOption = mode if mode in ("coordinate", "route", "tasks") else "coordinate"
    all_phase_flags_unset = (
        include_phase7_agents is None and include_phase8_agents is None and include_phase9_agents is None
    )
    if prompt is not None and all_phase_flags_unset:
        members = build_domain_members(classify_domains(prompt), mcp_bundle, _make_model)
    else:
        enable_p7 = include_phase7_agents if include_phase7_agents is not None else (mode in ("route", "tasks"))
        enable_p8 = include_phase8_agents if include_phase8_agents is not None else (mode in ("route", "tasks"))
        enable_p9 = include_phase9_agents if include_phase9_agents is not None else (mode == "tasks")
        members = build_core_agents(mcp_bundle, _make_model)
        if enable_p7:
            members.extend([
                build_incident_sre_agent(_make_model(), mcp_bundle),
                build_appsec_triage_agent(_make_model()),
                build_falsifier_agent(_make_model()),
                *build_governance_agents(_make_model()),
            ])
        if enable_p8:
            members.extend([
                *build_personal_agents(_make_model(), mcp_bundle),
                *build_business_agents(_make_model(), mcp_bundle),
                *build_creative_sales_agents(_make_model(), mcp_bundle),
                *build_lifestyle_agents(_make_model(), mcp_bundle),
            ])
        if enable_p9:
            members.extend(build_finance_markets_agents(_make_model(), mcp_bundle))

    return Team(
        name="OpsSupervisor",
        mode=resolved_mode,
        model=_make_model(),
        members=members,
        instructions=[
            "אתה המתזמר של DevWorkspace Ops Crew.",
            "הפעל אך ורק את הסוכנים הרלוונטיים ישירות לבקשת המשתמש (אל תפעיל סוכנים שאינם נדרשים למשימה הנוכחית).",
            "רק כאשר התבקש בריף בוקר או סריקה רוחבית מלאה, שלב בין Gmail, Calendar, Drive ו-GitHub.",
            "אם המשתמש מבקש לשמור טיוטה ב-Gmail (מייל חדש, תיאור משרה, פנייה או תגובה) — העבר ל-GmailTriageAgent כדי שייצור טיוטה דרך request_gmail_draft (עם כתובת נמען אמיתית אם צוינה/נמצאה במיילים, או עם to='' ללא נמען אם לא צוינה כתובת).",
            "אם המשתמש מבקש לשלוח מייל בפועל או לזמן פגישה לפי שם פרטי בלבד ללא כתובת מייל, בדוק קודם במיילים האחרונים אם קיימת כתובת אמיתית. אם לא נמצאה כתובת — לעולם אל תמציא כתובת פיקטיבית (כמו example.com); בקש מהמשתמש את כתובת המייל לפני הפקדת הפעולה.",
            "אחד את הממצאים לתשובה ברורה ותמציתית בעברית.",
            "כאשר מציגים קישור למייל ב-Gmail, השתמש תמיד בקישור הדפדפן https://mail.google.com/mail/u/0/#inbox/<message_id> ולעולם אל תציג כתובות API של gmail.googleapis.com.",
            "אם פעולות כתיבה בוצעו אוטומטית (Auto-executed), ציין שהן כבר בוצעו בפועל; אם הן בתור HITL, ציין שהן ממתינות לאישור.",
        ],
        markdown=True,
    )


def build_fast_ops_agent(
    mcp_bundle: MCPToolBundle,
    *,
    prompt: str | None = None,
    max_tools: int | None = None,
) -> Agent:
    """Build a single unified low-RPM OpsAgent holding workspace tools directly."""
    api_key = settings.google_api_key or None
    model_id, _ = _resolve_agent_model_ids()
    model = Gemini(id=model_id, api_key=api_key, retries=1, delay_between_retries=2, exponential_backoff=True)

    base_tools: dict[str, list[Any]] = {
        "core": [search_hybrid_specs],
        "workspace": [
            mcp_bundle.gmail or fetch_unread_emails_mock, request_gmail_draft, request_gmail_send,
            mcp_bundle.drive or list_drive_inbox_mock, search_project_specs_rag,
            search_specs_elasticsearch, index_doc_to_rag, request_drive_organize,
            request_drive_upload_pdf, mcp_bundle.calendar or list_upcoming_calendar_events_mock,
            request_calendar_event,
        ],
        "github_devops": [
            mcp_bundle.github or list_open_github_items_mock, get_github_pr_diff,
            request_github_issue, request_github_pr_review,
        ],
        "creative_social": [request_canva_create_design, request_canva_export_design],
        "personal_lifeops": [get_youtube_transcript],
    }
    if prompt is not None and settings.fast_ops_dynamic_tool_filter:
        tools = select_relevant_tools(
            prompt, mcp_bundle, base_tools, max_tools=max_tools or settings.fast_ops_max_tools
        )
    else:
        tools = [t for group in base_tools.values() for t in group]
        for extra in (
            mcp_bundle.jira, mcp_bundle.postgres, mcp_bundle.lifeops.notion,
            mcp_bundle.lifeops.slack, mcp_bundle.lifeops.todoist, mcp_bundle.lifestyle.canva,
            mcp_bundle.lifestyle.weather, mcp_bundle.lifestyle.spotify, mcp_bundle.lifestyle.airbnb,
            mcp_bundle.finance.tiingo, mcp_bundle.finance.coupler,
            *mcp_bundle.devops.active_tools(), *mcp_bundle.social_product.active_tools(),
            mcp_bundle.travel_health.flights, mcp_bundle.travel_health.strava,
            mcp_bundle.travel_health.garmin, mcp_bundle.travel_health.rss,
        ):
            if extra is not None:
                for fn in getattr(extra, "functions", {}).values():
                    _sanitize_gemini_schema(getattr(fn, "parameters", None))
                tools.append(extra)

    return Agent(
        name="FastOpsAgent",
        role="סוכן אחוד מהיר לניהול Gmail, Google Calendar, Google Drive, GitHub, Jira, PostgreSQL, Todoist, Canva, Figma, Weather, Notion, Slack, YouTube, Airbnb, Spotify, Tiingo וכלי Phase 11 (DevOps, Social/Product, Travel/Health)",
        model=model,
        tools=tools,
        instructions=[
            "אתה העוזר האישי המהיר של DevWorkspace Ops Crew הפועל ישירות מול המשתמש בטלגרם.",
            "הפעל אך ורק את הכלים הרלוונטיים לבקשת המשתמש (אפשר להפעיל כמה כלים במקביל באותו סיבוב כדי לחסוך זמן ובקשות).",
            f"מאגר ברירת המחדל ב-GitHub הוא '{settings.github_default_repo}' — השתמש בו כאשר לא צוין owner/repo.",
            "אם המשתמש מבקש לשמור טיוטה ב-Gmail (מייל חדש, תיאור משרה, פנייה או תגובה) — השתמש ישירות ב-request_gmail_draft (עם כתובת נמען אמיתית אם צוינה/נמצאה במיילים, או עם to='' ללא נמען אם לא צוינה כתובת).",
            "אם המשתמש מבקש לשלוח מייל בפועל או לזמן פגישה לפי שם פרטי בלבד ללא כתובת מייל, בדוק קודם במיילים האחרונים אם קיימת כתובת אמיתית. אם לא נמצאה כתובת — לעולם אל תמציא כתובת פיקטיבית (כמו example.com); בקש מהמשתמש את כתובת המייל לפני הפקדת הפעולה.",
            "בכל פעולת כתיבה (טיוטת מייל עם request_gmail_draft — גם עם נמען אמיתי וגם ללא נמען עם to='', שליחת מייל עם request_gmail_send, קביעת פגישה ביומן, העברת קובץ או העלאת דוח PDF לדרייב עם request_drive_upload_pdf, פתיחת Issue או ביקורת PR) השתמש בכלי ה-request_* המתאים.",
            "כאשר מציגים קישור למייל ב-Gmail, השתמש תמיד בקישור הדפדפן https://mail.google.com/mail/u/0/#inbox/<message_id> ולעולם אל תציג כתובות API של gmail.googleapis.com.",
            "כאשר חיפוש היברידי מחזיר confidence='low' או fallback_recommended=true, אל תאלתר ואל תמציא תשובה — השתמש בתוצאות ה-Fallback של כלי MCP חיים או בקש הבהרה מהמשתמש.",
            "בכל בקשת פלייליסט, שיר או מוזיקה, החזר תמיד קישורי YouTube חינמיים כברירת מחדל (והשתמש ב-Spotify רק אם המשתמש ביקש Spotify במפורש).",
            "כאשר המשתמש מבקש ליצור עיצוב חדש ב-Canva או לייצא עיצוב קיים ל-PDF/PNG/JPG/PPTX, השתמש תמיד ב-request_canva_create_design או request_canva_export_design כדי לשלוח כרטיס אישור (HITL Approve/Reject) לטלגרם.",
            f"בבקשות מזג אוויר/איכות אוויר (Tomorrow.io MCP), המר תמיד שם עיר ל-latitude/longitude עם units='metric'; אם לא צוינה עיר השתמש בברירת המחדל ראשון לציון ({settings.default_weather_city}: {settings.default_weather_lat:.4f}, {settings.default_weather_lng:.4f}), והדגש בראש ההודעה בעברית התראות פעולה (גשם >= 40%, עומס חום/קור, AQI חריג, אבקנים).",
            "כאשר המשתמש שולח קישור Figma (figma.com/design/<fileKey>/... או figma.com/file/<fileKey>/...), חלץ את ה-fileKey (ואת node-id אם קיים ב-URL) וקרא ישירות ל-get_figma_data כדי לנתח עיצוב, צבעים, טיפוגרפיה וקומפוננטות.",
            "ענה תמיד בעברית ברורה ותמציתית. אם הפעולות בוצעו אוטומטית (Auto-executed), ציין בבירור שהן כבר בוצעו בפועל.",
        ],
        markdown=True,
    )
