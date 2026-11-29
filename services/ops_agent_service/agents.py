from typing import Any

from agno.agent import Agent
from agno.models.google import Gemini
from agno.team import Team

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
    request_github_issue,
    request_github_pr_review,
    request_gmail_draft,
    search_hybrid_specs,
    search_project_specs_rag,
    search_specs_elasticsearch,
)

settings = get_ops_settings()


def build_ops_supervisor(mcp_bundle: MCPToolBundle) -> Team:
    model = Gemini(id=settings.gemini_model_id, api_key=settings.google_api_key or None)

    gmail_tools: list[Any] = [mcp_bundle.gmail] if mcp_bundle.gmail else [fetch_unread_emails_mock]
    gmail_tools.append(request_gmail_draft)

    drive_tools: list[Any] = [mcp_bundle.drive] if mcp_bundle.drive else [list_drive_inbox_mock]
    drive_tools.extend(
        [
            search_hybrid_specs,
            search_project_specs_rag,
            search_specs_elasticsearch,
            index_doc_to_rag,
            request_drive_organize,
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
        model=model,
        tools=gmail_tools,
        instructions=[
            "סווג מיילים לפי דחיפות (ראיונות עבודה, תקלות CI/CD, משימות).",
            "למיילים שדורשים תגובה, השתמש ב-request_gmail_draft להפקדת טיוטה לאישור אנושי.",
        ],
    )

    drive_agent = Agent(
        name="DriveLibrarianAgent",
        role="שולף הקשר ממסמכי SPEC דרך חיפוש היברידי (RRF), rag-service ו-search-service ומציע סידור קבצים",
        model=model,
        tools=drive_tools,
        instructions=[
            "העדף חיפוש היברידי דרך search_hybrid_specs, או השתמש ב-search_project_specs_rag ו-search_specs_elasticsearch.",
            "זהה קבצים בתיקיית Inbox והצע להעבירם דרך request_drive_organize.",
        ],
    )

    calendar_agent = Agent(
        name="GoogleCalendarAgent",
        role="בודק זמינות ביומן Google Calendar ומפקיד הצעות לזימון פגישות ב-hitl-service",
        model=model,
        tools=calendar_tools,
        instructions=[
            "בדוק אירועים קרובים וחלונות פנויים ביומן Google Calendar לפני הצעת מועד.",
            "כאשר זוהתה בקשה לפגישה או ראיון עבודה, הפקד הצעת אירוע דרך request_calendar_event לאישור אנושי.",
        ],
    )

    github_agent = Agent(
        name="GitHubDevOpsAgent",
        role="מנטר PRs, Issues וכישלונות CI ומציע פתיחת Issues ב-hitl-service",
        model=model,
        tools=github_tools,
        instructions=[
            "בדוק PRs פתוחים, Issues וכישלונות CI.",
            "אם זיהית תקלה שאין לה Issue פתוח, הפקד הצעה דרך request_github_issue.",
        ],
    )

    code_review_agent = Agent(
        name="CodeReviewAgent",
        role="סוקר Pull Requests מול מסמכי SPEC ומציע הערות ביקורת קוד מובנות דרך hitl-service",
        model=model,
        tools=[
            get_github_pr_diff,
            search_hybrid_specs,
            search_project_specs_rag,
            request_github_pr_review,
        ],
        instructions=[
            "שלוף את ה-diff של ה-Pull Request באמצעות get_github_pr_diff.",
            "השווה את השינויים בקוד למסמכי ה-SPEC והארכיטקטורה באמצעות search_hybrid_specs ו-search_project_specs_rag.",
            "אתר באגים, חריגות ממסמכי SPEC, סיכוני אבטחה או עקיפת HITL.",
            "הצע ביקורת קוד מובנית (APPROVE / REQUEST_CHANGES / COMMENT) באמצעות request_github_pr_review לאישור אנושי ב-HITL.",
        ],
    )

    return Team(
        name="OpsSupervisor",
        mode="coordinate",
        model=model,
        members=[gmail_agent, drive_agent, calendar_agent, github_agent, code_review_agent],
        instructions=[
            "אתה המתזמר של DevWorkspace Ops Crew.",
            "הפעל את סוכני Gmail, Drive, Google Calendar, GitHub ו-CodeReviewAgent לפי הצורך.",
            "שלב תרחישים חוצי-סוכנים: אם זוהתה הזמנה לראיון ב-Gmail, בדוק זמינות ב-GoogleCalendarAgent ושלוף הכנה מ-DriveLibrarianAgent; עבור סקירת PRs הפעל את CodeReviewAgent.",
            "אחד את הממצאים לסיכום קצר בעברית עם 3 פעולות מומלצות להיום.",
            "ציין במפורש אילו פעולות הועברו לתור ה-HITL וממתינות לאישור.",
        ],
        markdown=True,
    )
