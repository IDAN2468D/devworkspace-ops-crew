"""Phase 10.3 NL-to-Playbook DAG Compiler (Hebrew/English -> validated PlaybookDAG)."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Literal

from pydantic import BaseModel, Field

try:
    import yaml
except ImportError:  # pragma: no cover
    yaml = None  # type: ignore[assignment]

try:
    from shared.schemas_phase10 import PlaybookDAG, PlaybookStep  # type: ignore[import-not-found]
except ImportError:

    class PlaybookStep(BaseModel):  # type: ignore[no-redef]
        step_id: str
        agent_name: str
        instruction: str
        requires_hitl: bool = False
        on_failure: Literal["abort", "retry", "notify"] = "notify"
        depends_on: list[str] = Field(default_factory=list)

    class PlaybookDAG(BaseModel):  # type: ignore[no-redef]
        playbook_id: str
        tenant_id: str
        name: str
        trigger_cron: str | None = None
        trigger_topic: str | None = None
        steps: list[PlaybookStep]
        enabled: bool = True


class PlaybookValidationError(ValueError):
    """Raised when a PlaybookDAG fails structural, trigger, or DAG cycle validation."""


_CRON_RE = re.compile(r"\b(\d{1,2}|\*)\s+(\d{1,2}|\*)\s+(\d{1,2}|\*)\s+(\d{1,2}|\*)\s+(\d{1,2}|\*)\b")
_TOPIC_RE = re.compile(r"(?:topic|נושא)\s*[:=]\s*([a-zA-Z0-9._-]+)", re.IGNORECASE)
_HOUR_RE = re.compile(r"(?:ב-?|at\s+)(\d{1,2})(?::(\d{2}))?", re.IGNORECASE)
_SPLIT_RE = re.compile(r"\s*(?:->|;|\n+|\bואז\b|\bלאחר מכן\b|\bאחרי זה\b|\band then\b|\bthen\b)\s*", re.IGNORECASE)

_AGENT_RULES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("prometheus", "tempo", "alert", "sre", "latency", "תקלה", "התראה", "שרת", "לוגים"), "IncidentSREAgent"),
    (("cve", "security", "osv", "rug pull", "אבטחה", "פגיעות", "סרוק"), "SecurityAppSecAgent"),
    (("ci", "pytest", "ruff", "build", "pr", "patch", "טסט", "בדיקות", "תיקון"), "CIHealerAgent"),
    (("portfolio", "market", "fx", "cashflow", "שוק", "מניות", "דולר", "תזרים"), "MarketAndPortfolioWatcherAgent"),
    (("telegram", "slack", "notify", "email", "שלח", "התרא", "דווח", "סיכום"), "NotificationAgent"),
)
_WRITE_KEYS = (
    "deploy", "restart", "delete", "merge", "open pr", "create issue", "rollback",
    "פרוס", "הפעל מחדש", "מחק", "מזג", "פתח pr", "צור משימה", "שלח מייל",
)
_TOPIC_RULES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("ci fail", "workflow fail", "כשלון ci", "נכשל ci", "בדיקות נכשלו"), "github.workflow.failed"),
    (("pull request", "pr נפתח", "pr opened"), "github.pr.opened"),
    (("rug pull", "tool poisoning", "mcp security", "התראת אבטחה"), "mcp.security.alert"),
    (("alert", "prometheus", "התראה", "תקלה"), "ops.alert.fired"),
)


def _extract_cron(text: str) -> str | None:
    if m := _CRON_RE.search(text):
        return " ".join(m.groups())
    low, hm = text.lower(), _HOUR_RE.search(text)
    hr, mn = (int(hm.group(1)) % 24 if hm else 8), (int(hm.group(2)) % 60 if (hm and hm.group(2)) else 0)
    if any(k in low for k in ("כל שעה", "every hour", "hourly")):
        return "0 * * * *"
    if any(k in low for k in ("כל יום שני", "every monday")):
        return f"{mn} {hr} * * 1"
    if any(k in low for k in ("כל יום ראשון", "every sunday")):
        return f"{mn} {hr} * * 0"
    if any(k in low for k in ("כל בוקר", "כל יום", "every morning", "daily", "every day")):
        return f"{mn} {hr} * * *"
    return None


def _extract_topic(text: str) -> str | None:
    if m := _TOPIC_RE.search(text):
        return m.group(1)
    low = text.lower()
    return next((t for ks, t in _TOPIC_RULES if any(k in low for k in ks)), None)


def _infer_on_failure(low: str) -> Literal["abort", "retry", "notify"]:
    if any(k in low for k in ("abort", "stop on fail", "עצור", "בטל בכשלון")):
        return "abort"
    return "retry" if any(k in low for k in ("retry", "נסה שוב", "חזור")) else "notify"


def validate_playbook_dag(
    dag: PlaybookDAG, *, dependencies: dict[str, list[str]] | None = None, allow_manual: bool = True
) -> PlaybookDAG:
    """Validate step uniqueness, references, cron syntax, and acyclicity (DFS 3-color)."""
    if not dag.playbook_id.strip() or not dag.tenant_id.strip() or not dag.name.strip():
        raise PlaybookValidationError("playbook_id, tenant_id, and name must be non-empty")
    if not dag.steps:
        raise PlaybookValidationError("PlaybookDAG must contain at least one step")
    if not allow_manual and not dag.trigger_cron and not dag.trigger_topic:
        raise PlaybookValidationError("PlaybookDAG must specify trigger_cron or trigger_topic")
    if dag.trigger_cron and len(dag.trigger_cron.split()) != 5:
        raise PlaybookValidationError(f"Invalid 5-field cron expression: {dag.trigger_cron}")

    seen: set[str] = set()
    adj: dict[str, list[str]] = {}
    for step in dag.steps:
        sid = step.step_id.strip()
        if not sid:
            raise PlaybookValidationError("Step step_id cannot be empty")
        if sid in seen:
            raise PlaybookValidationError(f"Duplicate step_id detected: '{sid}'")
        seen.add(sid)
        adj[sid] = list(getattr(step, "depends_on", []) or []) + list((dependencies or {}).get(sid, []))

    for sid, deps in adj.items():
        if missing := [d for d in deps if d not in seen]:
            raise PlaybookValidationError(f"Step '{sid}' depends on unknown step '{missing[0]}'")

    color: dict[str, int] = {sid: 0 for sid in seen}

    def _dfs(node: str) -> None:
        color[node] = 1
        for nxt in adj[node]:
            if color[nxt] == 1:
                raise PlaybookValidationError(f"Cycle detected involving step '{node}' -> '{nxt}'")
            if color[nxt] == 0:
                _dfs(nxt)
        color[node] = 2

    for sid in seen:
        if color[sid] == 0:
            _dfs(sid)
    return dag


def compile_nl_to_playbook(
    description: str, *, tenant_id: str = "default", name: str | None = None, enabled: bool = False
) -> PlaybookDAG:
    """Compile a Hebrew or English natural-language automation request into a PlaybookDAG."""
    text = (description or "").strip()
    if not text:
        raise PlaybookValidationError("Playbook description cannot be empty")
    parts = [p.strip(" .,-") for p in _SPLIT_RE.split(text) if p.strip(" .,-")] or [text]
    steps: list[PlaybookStep] = []
    for idx, part in enumerate(parts, start=1):
        low = part.lower()
        agent = next((ag for ks, ag in _AGENT_RULES if any(k in low for k in ks)), "OpsSupervisor")
        kw: dict[str, Any] = {
            "step_id": f"step_{idx}", "agent_name": agent, "instruction": part,
            "requires_hitl": any(k in low for k in _WRITE_KEYS), "on_failure": _infer_on_failure(low),
        }
        if "depends_on" in PlaybookStep.model_fields and idx > 1:
            kw["depends_on"] = [f"step_{idx - 1}"]
        steps.append(PlaybookStep(**kw))

    digest = hashlib.sha256(f"{tenant_id}:{text}".encode()).hexdigest()[:10]
    dag = PlaybookDAG(
        playbook_id=f"pb_{digest}", tenant_id=tenant_id, name=(name or text[:60]).strip(),
        trigger_cron=_extract_cron(text), trigger_topic=_extract_topic(text), steps=steps, enabled=enabled,
    )
    return validate_playbook_dag(dag, allow_manual=True)


def export_playbook(dag: PlaybookDAG, fmt: Literal["yaml", "json"] = "yaml") -> str:
    """Serialize a validated PlaybookDAG to YAML or JSON."""
    payload = dag.model_dump(mode="json")
    if fmt == "json" or yaml is None:
        return json.dumps(payload, ensure_ascii=False, indent=2)
    return str(yaml.safe_dump(payload, sort_keys=False, allow_unicode=True))


def build_playbook_hitl_payload(dag: PlaybookDAG, *, requested_by: str = "system") -> dict[str, Any]:
    """Build a HITL MEDIUM approval payload for activating a compiled playbook."""
    return {
        "action_type": "playbook_activate", "risk_level": "MEDIUM", "ttl_seconds": 1800,
        "allow_auto_approve": False, "tenant_id": dag.tenant_id, "requested_by": requested_by,
        "reason": f"Activate compiled playbook '{dag.name}' ({dag.playbook_id}) with {len(dag.steps)} steps",
        "payload": dag.model_dump(mode="json"),
    }
