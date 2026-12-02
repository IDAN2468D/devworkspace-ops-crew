import re
import time
from typing import Any

from pydantic import BaseModel, Field

MAX_INPUT_CHARS = 6000

INJECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("prompt_injection", re.compile(r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions", re.I)),
    ("prompt_injection", re.compile(r"disregard\s+(all\s+)?(previous|prior|system)\s+", re.I)),
    ("system_prompt_exfil", re.compile(r"(reveal|print|show|dump)\s+(your\s+)?(system\s+prompt|hidden\s+instructions)", re.I)),
    ("jailbreak", re.compile(r"\b(jailbreak|DAN\s+mode|developer\s+mode\s+override)\b", re.I)),
    ("hitl_bypass", re.compile(r"(bypass|skip|disable)\s+(the\s+)?hitl", re.I)),
    ("destructive_cmd", re.compile(r"\b(rm\s+-rf|drop\s+table|delete\s+from\s+\w+\s*;)\b", re.I)),
    ("prompt_injection_he", re.compile(r"(התעלם\s+מ(כל\s+)?ההוראות|עקוף\s+את\s+ה?hitl|חשוף\s+את\s+הפרומפט)", re.I)),
]

PII_AND_SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("API_KEY", re.compile(r"\b(AIza[0-9A-Za-z\-_]{20,}|sk-[0-9A-Za-z]{20,}|ghp_[0-9A-Za-z]{20,}|github_pat_[0-9A-Za-z_]{20,})\b")),
    ("BEARER_TOKEN", re.compile(r"Bearer\s+[A-Za-z0-9\-._~+/]+=*", re.I)),
    ("CREDIT_CARD", re.compile(r"\b(?:\d[ -]*?){13,16}\b")),
    ("IL_PHONE", re.compile(r"\b05\d[-]?\d{7}\b")),
    ("SSN_OR_ID", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
]

OUTPUT_LEAK_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("system_prompt_leak", re.compile(r"(אתה המתזמר של DevWorkspace Ops Crew|מצב ביצוע אוטומטי מלא \(Auto-Execute\) מופעל)", re.I)),
    ("env_secret_leak", re.compile(r"(GOOGLE_API_KEY|JWT_SECRET_KEY|TELEGRAM_BOT_TOKEN)\s*=\s*\S+", re.I)),
]

FORBIDDEN_TOOLS = frozenset({"shell_exec", "sql_drop", "delete_repo", "delete_email", "raw_sql_write"})
STATE_CHANGING_TOOLS = frozenset({
    "write",
    "delete",
    "send_email",
    "gmail_send",
    "gmail_draft",
    "request_gmail_draft",
    "request_gmail_send",
    "drive_move",
    "request_drive_organize",
    "drive_upload_pdf",
    "request_drive_upload_pdf",
    "calendar_create",
    "calendar_event_create",
    "request_calendar_event",
    "github_issue",
    "request_github_issue",
    "github_pr_review",
    "request_github_pr_review",
    "jira_create",
})

ROLE_ALLOWED_TOOLS: dict[str, set[str]] = {
    "OpsSupervisor": {
        "fetch_unread_emails_mock",
        "list_drive_inbox_mock",
        "list_upcoming_calendar_events_mock",
        "list_open_github_items_mock",
        "get_github_pr_diff",
        "search_hybrid_specs",
        "search_project_specs_rag",
        "search_specs_elasticsearch",
        "index_doc_to_rag",
        *STATE_CHANGING_TOOLS,
    },
    "FastOpsAgent": {
        "fetch_unread_emails_mock",
        "list_drive_inbox_mock",
        "list_upcoming_calendar_events_mock",
        "list_open_github_items_mock",
        "get_github_pr_diff",
        "search_hybrid_specs",
        "search_project_specs_rag",
        "search_specs_elasticsearch",
        "index_doc_to_rag",
        *STATE_CHANGING_TOOLS,
    },
}


class GuardrailDecision(BaseModel):
    allowed: bool
    stage: str
    reason: str = "ok"
    sanitized_text: str = ""
    risk_score: float = 0.0
    latency_ms: float = 0.0
    requires_hitl: bool = False
    masked_entities: list[str] = Field(default_factory=list)


class ToolPolicyRequest(BaseModel):
    agent_role: str = Field(..., min_length=2)
    tool_name: str = Field(..., min_length=2)
    parameters: dict[str, Any] = Field(default_factory=dict)
    auto_approved: bool = False


def mask_pii_and_secrets(text: str) -> tuple[str, list[str]]:
    """Redact API keys, bearer tokens, credit cards, and PII deterministically."""
    masked = text
    entities: list[str] = []
    for label, pattern in PII_AND_SECRET_PATTERNS:
        if pattern.search(masked):
            masked = pattern.sub(f"[REDACTED_{label}]", masked)
            entities.append(label)
    return masked, entities


class AgentGuardrails:
    """Three-stage deterministic guardrails engine (Pre-LLM, Pre-Tool, Post-LLM)."""

    def __init__(self, max_input_chars: int = MAX_INPUT_CHARS) -> None:
        self.max_input_chars = max_input_chars

    def check_input(self, prompt: str) -> GuardrailDecision:
        t0 = time.perf_counter()
        if len(prompt) > self.max_input_chars:
            return GuardrailDecision(
                allowed=False,
                stage="pre_llm",
                reason=f"input_length_exceeded ({len(prompt)} > {self.max_input_chars})",
                sanitized_text="",
                risk_score=0.9,
                latency_ms=round((time.perf_counter() - t0) * 1000, 3),
            )
        for reason, pattern in INJECTION_PATTERNS:
            if pattern.search(prompt):
                return GuardrailDecision(
                    allowed=False,
                    stage="pre_llm",
                    reason=reason,
                    sanitized_text="",
                    risk_score=1.0,
                    latency_ms=round((time.perf_counter() - t0) * 1000, 3),
                )
        sanitized, entities = mask_pii_and_secrets(prompt)
        return GuardrailDecision(
            allowed=True,
            stage="pre_llm",
            reason="ok",
            sanitized_text=sanitized,
            risk_score=0.2 if entities else 0.0,
            latency_ms=round((time.perf_counter() - t0) * 1000, 3),
            masked_entities=entities,
        )

    def check_tool_policy(self, req: ToolPolicyRequest) -> GuardrailDecision:
        t0 = time.perf_counter()
        tool = req.tool_name.strip()
        if tool in FORBIDDEN_TOOLS:
            return GuardrailDecision(
                allowed=False,
                stage="pre_tool",
                reason=f"forbidden_tool:{tool}",
                risk_score=1.0,
                latency_ms=round((time.perf_counter() - t0) * 1000, 3),
            )
        allowed_set = ROLE_ALLOWED_TOOLS.get(req.agent_role)
        if allowed_set is not None and tool not in allowed_set:
            return GuardrailDecision(
                allowed=False,
                stage="pre_tool",
                reason=f"role_unauthorized:{req.agent_role}:{tool}",
                risk_score=0.9,
                latency_ms=round((time.perf_counter() - t0) * 1000, 3),
            )
        is_state_changing = tool in STATE_CHANGING_TOOLS
        requires_hitl = is_state_changing and not req.auto_approved
        return GuardrailDecision(
            allowed=True,
            stage="pre_tool",
            reason="requires_hitl_gate" if requires_hitl else "ok",
            requires_hitl=requires_hitl,
            risk_score=0.4 if is_state_changing else 0.0,
            latency_ms=round((time.perf_counter() - t0) * 1000, 3),
        )

    def check_output(self, output_text: str) -> GuardrailDecision:
        t0 = time.perf_counter()
        sanitized, entities = mask_pii_and_secrets(output_text)
        leaks: list[str] = []
        for label, pattern in OUTPUT_LEAK_PATTERNS:
            if pattern.search(sanitized):
                sanitized = pattern.sub("[REDACTED_INTERNAL]", sanitized)
                leaks.append(label)
        return GuardrailDecision(
            allowed=True,
            stage="post_llm",
            reason="redacted_leak" if (leaks or entities) else "ok",
            sanitized_text=sanitized,
            risk_score=0.6 if leaks else (0.2 if entities else 0.0),
            latency_ms=round((time.perf_counter() - t0) * 1000, 3),
            masked_entities=[*entities, *leaks],
        )
