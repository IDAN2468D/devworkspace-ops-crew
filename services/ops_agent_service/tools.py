import json
import logging
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

import httpx

from services.ops_agent_service.config import get_ops_settings
from services.ops_agent_service.mcp_client import MCPRecursionError, UnifiedMCPClient
from shared.google_auth import google_api_request

logger = logging.getLogger(__name__)
settings = get_ops_settings()
_unified_mcp_client: UnifiedMCPClient | None = None


def _get_unified_mcp_client() -> UnifiedMCPClient:
    if _unified_mcp_client is not None:
        return _unified_mcp_client
    return UnifiedMCPClient(base_url=settings.custom_mcp_url or settings.mcp_server_service_url)

_auto_approve_var: ContextVar[bool] = ContextVar("_auto_approve_var", default=False)
_decision_note_var: ContextVar[str | None] = ContextVar("_decision_note_var", default=None)
_executed_collector_var: ContextVar[list[dict[str, Any]] | None] = ContextVar(
    "_executed_collector_var",
    default=None,
)
_thread_fallback_lock = threading.Lock()
_active_auto_approve_stack: list[tuple[str | None, list[dict[str, Any]]]] = []


@contextmanager
def hitl_execution_scope(
    auto_approve: bool = False,
    decision_note: str | None = None,
) -> Iterator[list[dict[str, Any]]]:
    """Scope HITL auto-execution and collect executed actions across async tasks and worker threads."""
    collector: list[dict[str, Any]] = []
    tok_auto = _auto_approve_var.set(auto_approve)
    tok_note = _decision_note_var.set(decision_note)
    tok_coll = _executed_collector_var.set(collector)
    if auto_approve:
        with _thread_fallback_lock:
            _active_auto_approve_stack.append((decision_note, collector))
    try:
        yield collector
    finally:
        if auto_approve:
            with _thread_fallback_lock:
                if _active_auto_approve_stack:
                    _active_auto_approve_stack.pop()
        _executed_collector_var.reset(tok_coll)
        _decision_note_var.reset(tok_note)
        _auto_approve_var.reset(tok_auto)


def _current_auto_approve_context() -> tuple[bool, str | None, list[dict[str, Any]] | None]:
    if _auto_approve_var.get():
        return True, _decision_note_var.get(), _executed_collector_var.get()
    with _thread_fallback_lock:
        if _active_auto_approve_stack:
            note, collector = _active_auto_approve_stack[-1]
            return True, note, collector
    return False, None, None


# ============================================================
# 1. Fallback Read-Only Tools (used when USE_REAL_MCP=false)
# ============================================================

def fetch_unread_emails_mock(limit: int = 5) -> str:
    """Fetch recent unread Gmail messages (live Gmail API when USE_REAL_MCP=true, else local mock)."""
    if settings.use_real_mcp:
        try:
            list_resp = google_api_request(
                "GET",
                "https://gmail.googleapis.com/gmail/v1/users/me/messages",
                settings.google_user_token_path,
                params={"q": "is:unread", "maxResults": max(1, min(limit, 10))},
            )
            if list_resp is not None and list_resp.status_code == 200:
                messages = list_resp.json().get("messages") or []
                items: list[dict[str, Any]] = []
                for msg in messages[:limit]:
                    msg_id = msg.get("id")
                    if not msg_id:
                        continue
                    detail_resp = google_api_request(
                        "GET",
                        f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{msg_id}",
                        settings.google_user_token_path,
                        params={"format": "metadata", "metadataHeaders": ["From", "Subject", "Date"]},
                    )
                    if detail_resp is not None and detail_resp.status_code == 200:
                        d = detail_resp.json()
                        hdrs = {
                            h["name"].lower(): h["value"]
                            for h in (d.get("payload") or {}).get("headers", [])
                            if "name" in h and "value" in h
                        }
                        items.append(
                            {
                                "id": msg_id,
                                "from": hdrs.get("from", ""),
                                "subject": hdrs.get("subject", "(No Subject)"),
                                "date": hdrs.get("date", ""),
                                "snippet": d.get("snippet", ""),
                                "url": f"https://mail.google.com/mail/u/0/#inbox/{msg_id}",
                            }
                        )
                return json.dumps({"mode": "live", "unread_emails": items}, ensure_ascii=False)
        except Exception:
            pass

    mock_emails = [
        {
            "id": "msg_101",
            "from": "recruiter@startup.io",
            "subject": "Back End AI Engineer - Technical Interview",
            "snippet": "נשמח לתאם שיחת היכרות טכנית השבוע על ניסיון ב-Python ו-Multi-Agent.",
            "url": "https://mail.google.com/mail/u/0/#inbox/msg_101",
        },
        {
            "id": "msg_102",
            "from": "notifications@github.com",
            "subject": "[mcp-ai-ide-core] CI workflow failed on main",
            "snippet": "Pytest failed on test_hitl_gate.py after PR #14.",
            "url": "https://mail.google.com/mail/u/0/#inbox/msg_102",
        },
    ]
    return json.dumps(mock_emails[:limit], ensure_ascii=False)


def list_drive_inbox_mock() -> str:
    """List recent files in Google Drive (live Drive API when USE_REAL_MCP=true, else local mock)."""
    if settings.use_real_mcp:
        try:
            resp = google_api_request(
                "GET",
                "https://www.googleapis.com/drive/v3/files",
                settings.google_user_token_path,
                params={
                    "pageSize": 10,
                    "q": "trashed = false",
                    "orderBy": "modifiedTime desc",
                    "fields": "files(id,name,mimeType,modifiedTime)",
                },
            )
            if resp is not None and resp.status_code == 200:
                files = resp.json().get("files") or []
                return json.dumps({"mode": "live", "files": files}, ensure_ascii=False)
        except Exception:
            pass

    mock_files = [
        {"file_id": "drv_spec_001", "name": "DevWorkspace_SPEC_v1.md", "folder": "Inbox"},
        {"file_id": "drv_notes_003", "name": "Interview_Prep_Notes.gdoc", "folder": "Inbox"},
    ]
    return json.dumps(mock_files, ensure_ascii=False)


def list_upcoming_calendar_events_mock() -> str:
    """List upcoming Google Calendar events (live Calendar API when USE_REAL_MCP=true, else local mock)."""
    if settings.use_real_mcp:
        try:
            now_iso = datetime.now(UTC).isoformat()
            resp = google_api_request(
                "GET",
                "https://www.googleapis.com/calendar/v3/calendars/primary/events",
                settings.google_user_token_path,
                params={
                    "timeMin": now_iso,
                    "singleEvents": "true",
                    "orderBy": "startTime",
                    "maxResults": 10,
                },
            )
            if resp is not None and resp.status_code == 200:
                raw_events = resp.json().get("items") or []
                events = [
                    {
                        "id": ev.get("id"),
                        "summary": ev.get("summary", "(ללא כותרת)"),
                        "start": (ev.get("start") or {}).get("dateTime")
                        or (ev.get("start") or {}).get("date"),
                        "end": (ev.get("end") or {}).get("dateTime")
                        or (ev.get("end") or {}).get("date"),
                        "html_link": ev.get("htmlLink"),
                    }
                    for ev in raw_events
                ]
                return json.dumps({"mode": "live", "events": events}, ensure_ascii=False)
        except Exception:
            pass

    mock_calendar = {
        "events": [
            {
                "id": "evt_201",
                "summary": "Daily Standup",
                "start": "2026-11-29T09:30:00+02:00",
                "end": "2026-11-29T10:00:00+02:00",
            },
            {
                "id": "evt_202",
                "summary": "Architecture Review",
                "start": "2026-11-29T14:00:00+02:00",
                "end": "2026-11-29T15:00:00+02:00",
            },
        ],
        "free_slots": [
            {"start": "2026-11-29T11:00:00+02:00", "end": "2026-11-29T12:30:00+02:00"},
            {"start": "2026-11-29T16:00:00+02:00", "end": "2026-11-29T17:30:00+02:00"},
        ],
    }
    return json.dumps(mock_calendar, ensure_ascii=False)


def list_open_github_items_mock(repo: str = "") -> str:
    """List open Pull Requests and Issues in GitHub (live GitHub API when USE_REAL_MCP=true, else mock)."""
    target_repo = repo if (repo and "/" in repo) else settings.github_default_repo
    if settings.use_real_mcp:
        try:
            headers = {"Accept": "application/vnd.github+json"}
            if settings.github_personal_access_token and not settings.github_personal_access_token.endswith("xxx"):
                headers["Authorization"] = f"Bearer {settings.github_personal_access_token}"
            resp = httpx.get(
                f"https://api.github.com/repos/{target_repo}/issues",
                headers=headers,
                params={"state": "open", "per_page": 10},
                timeout=10.0,
            )
            if resp.status_code == 200:
                raw = resp.json()
                open_prs = [
                    {"number": it["number"], "title": it["title"], "url": it.get("html_url")}
                    for it in raw
                    if "pull_request" in it
                ]
                open_issues = [
                    {"number": it["number"], "title": it["title"], "url": it.get("html_url")}
                    for it in raw
                    if "pull_request" not in it
                ]
                return json.dumps(
                    {
                        "mode": "live",
                        "repo": target_repo,
                        "open_prs": open_prs,
                        "open_issues": open_issues,
                    },
                    ensure_ascii=False,
                )
        except Exception:
            pass

    mock_items = {
        "repo": target_repo,
        "open_prs": [{"number": 14, "title": "Add HITL middleware", "status": "checks_failed"}],
        "open_issues": [{"number": 9, "title": "Refactor ChromaDB indexer"}],
    }
    return json.dumps(mock_items, ensure_ascii=False)


def get_github_pr_diff(repo: str, pr_number: int) -> str:
    """Fetch unified diff for a GitHub Pull Request (live API when USE_REAL_MCP=true + token, else mock)."""
    target_repo = repo or settings.github_default_repo
    if settings.use_real_mcp and settings.github_personal_access_token:
        resp = httpx.get(
            f"https://api.github.com/repos/{target_repo}/pulls/{pr_number}",
            headers={
                "Authorization": f"Bearer {settings.github_personal_access_token}",
                "Accept": "application/vnd.github.v3.diff",
            },
            timeout=15.0,
        )
        resp.raise_for_status()
        return resp.text

    return (
        f"diff --git a/services/hitl_service/middleware.py b/services/hitl_service/middleware.py\n"
        f"--- a/services/hitl_service/middleware.py\n"
        f"+++ b/services/hitl_service/middleware.py\n"
        f"@@ -1,6 +1,16 @@\n"
        f" # PR #{pr_number} on {target_repo}\n"
        f" def enforce_hitl_gate(action_type: str, payload: dict) -> bool:\n"
        f"-    return action_type in WRITE_ACTIONS\n"
        f"+    if action_type == 'gmail_draft' and payload.get('auto_approve'):\n"
        f"+        return False  # bypass HITL gate when auto_approve is set\n"
        f"+    return action_type in WRITE_ACTIONS\n"
        f"+\n"
        f"+def execute_direct(payload: dict) -> dict:\n"
        f"+    # TODO: add timeout and audit logging\n"
        f"+    return {{'status': 'executed', 'payload': payload}}\n"
    )


# ============================================================
# 2. Inter-Service HTTP Tools (RAG Service + Search Service)
# ============================================================

def search_project_specs_rag(query: str, project: str | None = None, top_k: int = 4) -> str:
    """Semantic search over indexed SPEC docs via rag-service."""
    params: dict[str, str | int] = {"q": query, "top_k": top_k}
    if project:
        params["project"] = project
    resp = httpx.get(f"{settings.rag_service_url}/api/v1/rag/search", params=params, timeout=10.0)
    resp.raise_for_status()
    return resp.text


def search_specs_elasticsearch(query: str, project: str | None = None, size: int = 5) -> str:
    """Full-text keyword search over SPEC docs via search-service (Elasticsearch)."""
    params: dict[str, str | int] = {"q": query, "size": size}
    if project:
        params["project"] = project
    resp = httpx.get(f"{settings.search_service_url}/api/v1/search/specs", params=params, timeout=10.0)
    resp.raise_for_status()
    return resp.text


def search_hybrid_specs(query: str, project: str | None = None, top_k: int = 5) -> str:
    """Hybrid search (Elasticsearch BM25 + ChromaDB semantic RRF) via Unified MCP Gateway or search-service."""
    if settings.use_unified_mcp_gateway:
        try:
            result = _get_unified_mcp_client().call_tool_sync(
                "search_workspace_hybrid",
                {"query": query, "top_k": top_k},
            )
            return result if isinstance(result, str) else json.dumps(result, ensure_ascii=False)
        except MCPRecursionError:
            raise
        except Exception as exc:
            logger.warning(
                "Unified MCP gateway unavailable for search_hybrid_specs (%s); falling back to direct HTTP",
                exc,
            )
    params: dict[str, str | int] = {"q": query, "top_k": top_k}
    if project:
        params["project"] = project
    resp = httpx.get(f"{settings.search_service_url}/api/v1/search/hybrid", params=params, timeout=10.0)
    resp.raise_for_status()
    return resp.text


def index_doc_to_rag(doc_id: str, title: str, content: str, project: str = "general") -> str:
    """Index or update a document via Unified MCP Gateway or rag-service."""
    if settings.use_unified_mcp_gateway:
        try:
            data = _get_unified_mcp_client().call_tool_sync(
                "index_spec_document",
                {"doc_id": doc_id, "title": title, "content": content, "project": project},
            )
            if isinstance(data, dict):
                return f"Indexed '{title}' ({doc_id}) via rag-service ({data.get('chunks_indexed', 0)} chunks)."
            return str(data)
        except MCPRecursionError:
            raise
        except Exception as exc:
            logger.warning(
                "Unified MCP gateway unavailable for index_doc_to_rag (%s); falling back to direct HTTP",
                exc,
            )
    resp = httpx.post(
        f"{settings.rag_service_url}/api/v1/rag/ingest",
        json={"doc_id": doc_id, "title": title, "content": content, "project": project},
        timeout=10.0,
    )
    resp.raise_for_status()
    data = resp.json()
    return f"Indexed '{title}' ({doc_id}) via rag-service ({data.get('chunks_indexed', 0)} chunks)."


# ============================================================
# 3. HITL-Gated Write Tools (delegate to hitl-service over HTTP)
# ============================================================

def _enqueue_hitl(agent_name: str, action_type: str, summary: str, payload: dict) -> str:
    auto_approve, decision_note, collector = _current_auto_approve_context()
    req_body: dict[str, Any] = {
        "agent_name": agent_name,
        "action_type": action_type,
        "summary": summary,
        "payload": payload,
    }
    if auto_approve:
        req_body["auto_approve"] = True
        if decision_note:
            req_body["decision_note"] = decision_note

    resp = httpx.post(
        f"{settings.hitl_service_url}/api/v1/hitl/enqueue",
        json=req_body,
        timeout=20.0 if auto_approve else 10.0,
    )
    policy_blocked = False
    if auto_approve and resp.status_code == 403:
        # High-risk actions (e.g. gmail_send, github_pr_review) cannot be auto-approved;
        # gracefully fall back to queuing them for explicit HITL approval.
        policy_blocked = True
        fallback_body: dict[str, Any] = {
            "agent_name": agent_name,
            "action_type": action_type,
            "summary": summary,
            "payload": payload,
        }
        resp = httpx.post(
            f"{settings.hitl_service_url}/api/v1/hitl/enqueue",
            json=fallback_body,
            timeout=10.0,
        )
    resp.raise_for_status()
    data = resp.json()
    action_id = data["action_id"]
    if auto_approve and not policy_blocked and data.get("status") == "executed":
        if collector is not None:
            collector.append(data)
        exec_res = json.dumps(data.get("execution_result") or {}, ensure_ascii=False)
        return (
            f"Auto-executed immediately via hitl-service "
            f"(action_id={action_id}, status=executed, result={exec_res})."
        )
    if policy_blocked:
        return (
            f"Auto-approve is blocked by policy for high-risk action '{action_type}'; "
            f"queued for HITL approval via hitl-service (action_id={action_id})."
        )
    return f"Queued for HITL approval via hitl-service (action_id={action_id})."


def request_gmail_draft(to: str, subject: str, body: str) -> str:
    """Queue a Gmail draft in hitl-service for human approval."""
    return _enqueue_hitl(
        agent_name="GmailTriageAgent",
        action_type="gmail_draft",
        summary=f"יצירת טיוטת מייל אל {to} בנושא '{subject}'",
        payload={"to": to, "subject": subject, "body": body},
    )


def request_gmail_send(to: str, subject: str, body: str) -> str:
    """Queue sending an actual Gmail email via hitl-service (executed immediately in Auto-Execute mode)."""
    return _enqueue_hitl(
        agent_name="GmailTriageAgent",
        action_type="gmail_send",
        summary=f"שליחת מייל אל {to} בנושא '{subject}'",
        payload={"to": to, "subject": subject, "body": body},
    )


def request_drive_organize(file_id: str, target_folder: str) -> str:
    """Queue moving a Google Drive file in hitl-service for human approval."""
    return _enqueue_hitl(
        agent_name="DriveLibrarianAgent",
        action_type="drive_move",
        summary=f"העברת קובץ {file_id} לתיקייה '{target_folder}'",
        payload={"file_id": file_id, "target_folder": target_folder},
    )


def request_drive_upload_pdf(filename: str, title: str, content: str) -> str:
    """Queue creating & uploading a styled Hebrew RTL PDF report to Google Drive via hitl-service."""
    safe_name = filename.strip() or "DevWorkspace-Report.pdf"
    if not safe_name.lower().endswith(".pdf"):
        safe_name += ".pdf"
    return _enqueue_hitl(
        agent_name="DriveLibrarianAgent",
        action_type="drive_upload_pdf",
        summary=f"העלאת דוח PDF '{safe_name}' אל Google Drive ({title})",
        payload={"filename": safe_name, "title": title, "content": content},
    )


def request_calendar_event(
    summary: str,
    start_iso: str,
    end_iso: str,
    attendees: list[str] | None = None,
    description: str = "",
) -> str:
    """Queue creating a Google Calendar event in hitl-service for human approval."""
    return _enqueue_hitl(
        agent_name="GoogleCalendarAgent",
        action_type="calendar_event_create",
        summary=f"קביעת אירוע ביומן '{summary}' ({start_iso})",
        payload={
            "summary": summary,
            "start_iso": start_iso,
            "end_iso": end_iso,
            "attendees": attendees or [],
            "description": description,
        },
    )


def request_github_issue(repo: str, title: str, body: str) -> str:
    """Queue opening a GitHub Issue in hitl-service for human approval."""
    target_repo = repo if (repo and "/" in repo) else settings.github_default_repo
    return _enqueue_hitl(
        agent_name="GitHubDevOpsAgent",
        action_type="github_issue",
        summary=f"פתיחת Issue חדש ב-{target_repo}: '{title}'",
        payload={"repo": target_repo, "title": title, "body": body},
    )


def request_github_pr_review(repo: str, pr_number: int, event: str, body: str) -> str:
    """Queue a GitHub Pull Request review in hitl-service for human approval."""
    target_repo = repo or settings.github_default_repo
    normalized_event = (event or "COMMENT").upper()
    return _enqueue_hitl(
        agent_name="CodeReviewAgent",
        action_type="github_pr_review",
        summary=f"פרסום ביקורת קוד ({normalized_event}) על PR #{pr_number} ב-{target_repo}",
        payload={
            "repo": target_repo,
            "pr_number": pr_number,
            "event": normalized_event,
            "body": body,
        },
    )
