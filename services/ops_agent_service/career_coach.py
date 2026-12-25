"""Phase 34B: Career fit scorer, interview drill generator, and tenant-isolated application tracker."""

from __future__ import annotations

import os
import re
import sqlite3
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from services.ops_agent_service.guardrails import AgentGuardrails, wrap_untrusted_data
from shared.schemas_phase34_career import (
    ApplicationStatus,
    CareerApplicationRecord,
    InterviewDifficulty,
    InterviewDrillQuestion,
    InterviewTopic,
    JobMatchReport,
)

_DEFAULT_GUARD = AgentGuardrails()
_CLOSE_TAG_RE = re.compile(r"</\s*untrusted_data\s*>", re.IGNORECASE)
DEFAULT_PROFILE_SKILLS: tuple[str, ...] = (
    "python", "fastapi", "kubernetes", "docker", "kafka", "redis",
    "postgresql", "rag", "ai agents", "mcp", "pytest", "prometheus",
    "github actions", "microservices",
)
_SKILL_TAXONOMY: tuple[str, ...] = (
    "python", "fastapi", "django", "flask", "kubernetes", "docker", "kafka", "redis",
    "postgresql", "sql", "mongodb", "elasticsearch", "rust", "go", "golang", "java",
    "typescript", "javascript", "react", "node.js", "aws", "gcp", "azure", "terraform",
    "ci/cd", "github actions", "prometheus", "grafana", "opentelemetry", "langchain",
    "agno", "mcp", "rag", "llm", "ai agents", "system design", "pytest", "playwright",
    "linux", "git", "microservices", "grpc", "graphql", "rest", "chromadb",
)
_DRILL_BANK: dict[InterviewTopic, dict[str, Any]] = {
    "system_design": {
        "question": "תכנן מערכת התראות בזמן אמת ל-1M משתמשים עם Idempotency, Retry ו-Dead Letter Queue.",
        "rubric_points": [
            "הפרדה ברורה בין Ingestion, Queue (Kafka) ועיבוד אסינכרוני",
            "מנגנון Idempotency Key ומניעת כפילויות",
            "אסטרטגיית Retry/Backoff, DLQ ו-Observability (SLOs/Tracing)",
            "טיפול ב-Backpressure ו-Multi-Tenant isolation",
        ],
        "sample_outline": ["דרישות וקנה מידה (QPS/Latency)", "תרשים רכיבים ו-Kafka partitioning", "כשלים, DLQ ושחזור"],
        "hints_he": ["הגדר SLA לפני בחירת בסיס נתונים", "התייחס לעלות זמינות גבוהה מול מורכבות"],
    },
    "python_backend": {
        "question": "איך היית מאתר ומתקן צוואר בקבוק של event-loop חסום בשירות FastAPI עם asyncio ו-PostgreSQL?",
        "rubric_points": [
            "זיהוי קריאות I/O סינכרוניות או עבודת CPU שחוסמת את ה-event loop",
            "שימוש ב-connection pooling, timeouts ו-asyncio.to_thread / workers",
            "מדידה בעזרת OpenTelemetry spans ופרופיילינג",
        ],
        "sample_outline": ["שחזור ומדידה (p95/p99)", "הפרדת blocking I/O ו-CPU", "אימות עומסים והוספת guardrail"],
        "hints_he": ["בדוק גם pool exhaustion ב-SQLAlchemy", "הבחן בין threads ל-processes"],
    },
    "ai_agents": {
        "question": "כיצד תתכנן מערכת Multi-Agent מאובטחת בפרודקשן מפני Indirect Prompt Injection ופעולות בלתי-הפיכות?",
        "rubric_points": [
            "בידוד תוכן חיצוני (<untrusted_data>) לפני הזנה ל-LLM",
            "Pre-Tool RBAC/Policy Guard והפרדת כלי Read-Only מול Write",
            "שער Human-In-The-Loop (HITL) לפעולות HIGH/CRITICAL עם TTL ו-Audit",
            "Evals דטרמיניסטיים ומדדי רגרסיה ב-CI",
        ],
        "sample_outline": ["מודל איומים (OWASP Agentic)", "שכבות Guardrails + HITL", "ניטור, Tracing ו-Red-Team Evals"],
        "hints_he": ["אל תסמוך רק על System Prompt לאכיפת אבטחה", "הגבל רקורסיה ולולאות כלים"],
    },
    "kubernetes": {
        "question": "פוד בפרודקשן נכנס ל-CrashLoopBackOff מיד אחרי פריסה חדשה ב-K8s — מה סדר הדיאגנוסטיקה שלך?",
        "rubric_points": [
            "בדיקת describe pod, events, exit code וקוד 137 (OOMKilled) מול 1/2",
            "לוגים נוכחיים ו---previous, בדיקת readiness/liveness probes",
            "אימות ConfigMaps/Secrets, מיגרציות DB ו-rollback בטוח",
        ],
        "sample_outline": ["Triage ראשוני (kubectl describe/logs)", "אבחון Config/Memory/Probes", "מיתון מהיר ו-Postmortem"],
        "hints_he": ["הבדל בין בעיית startup ל-liveness probe אגרסיבי", "שקול InitContainer למיגרציות"],
    },
}


def _connect_db(db_path: str | Path | None = None) -> sqlite3.Connection:
    path = Path(str(db_path or os.getenv("CAREER_DB_PATH") or "data/career_applications.db").strip())
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute(
        "CREATE TABLE IF NOT EXISTS career_applications ("
        "app_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, company TEXT NOT NULL, "
        "role TEXT NOT NULL, status TEXT NOT NULL, notes TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL)"
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_career_apps_tenant ON career_applications(tenant_id, updated_at)")
    conn.commit()
    return conn


def _isolate_posting(raw_text: str) -> str:
    cleaned = _CLOSE_TAG_RE.sub("[/untrusted_data]", (raw_text or "").strip())
    decision = _DEFAULT_GUARD.check_untrusted_data(cleaned[:4000], source="job_posting")
    return decision.sanitized_text if decision.allowed else wrap_untrusted_data(cleaned[:1200], source="job_posting")


def match_job_description(
    job_description: str, user_skills: list[str] | None = None, *,
    role_title: str = "Software Engineer", company: str = "", tenant_id: str = "default",
) -> JobMatchReport:
    """Compute deterministic 0-100 job fit score without fabricating missing credentials."""
    raw = (job_description or "").strip()
    lowered = f" {raw.lower()} "
    required = [s for s in _SKILL_TAXONOMY if re.search(rf"(?<![a-z0-9]){re.escape(s)}(?![a-z0-9])", lowered)]
    if not required:
        required = [tok.lower() for tok in re.findall(r"[A-Za-z][A-Za-z0-9+#.-]{1,20}", raw)][:8]
    profile = {s.strip().lower() for s in (user_skills if user_skills is not None else DEFAULT_PROFILE_SKILLS) if s.strip()}
    matched = [s for s in required if s in profile]
    missing = [s for s in required if s not in profile]
    score = round((len(matched) / len(required)) * 100) if required else 0
    bullets = [f"ניסיון מוכח ב-{s} במערכות פרודקשן ו-CI/CD." for s in matched[:4]] or ["מומלץ להוסיף מילות מפתח שתואמות לניסיון בפועל בלבד."]
    return JobMatchReport(
        role_title=role_title, company=company, tenant_id=(tenant_id or "default").strip() or "default",
        fit_score=max(0, min(100, score)), matched_skills=matched, missing_skills=missing,
        tailored_cv_bullets=bullets, isolated_posting=_isolate_posting(raw)[:800],
        summary_he=f"התאמה למשרה {role_title}: {score}/100 ({len(matched)} מתוך {len(required)} מיומנויות).", read_only=True,
    )


def generate_interview_drill(topic: str = "system_design", difficulty: InterviewDifficulty = "senior") -> InterviewDrillQuestion:
    """Generate a structured technical interview drill with rubric and hints."""
    key = (topic or "system_design").strip().lower()
    resolved: InterviewTopic = key if key in _DRILL_BANK else "system_design"  # type: ignore[assignment]
    item = _DRILL_BANK[resolved]
    return InterviewDrillQuestion(
        topic=resolved, difficulty=difficulty, question=item["question"],
        rubric_points=list(item["rubric_points"]), sample_outline=list(item["sample_outline"]),
        hints_he=list(item["hints_he"]), read_only=True,
    )


def track_application(
    *, company: str, role: str, status: ApplicationStatus = "saved",
    notes: str = "", tenant_id: str = "default", db_path: str | Path | None = None,
) -> CareerApplicationRecord:
    """Insert a tenant-isolated job application record (auto-creates table if missing)."""
    tid, app_id, now_iso = (tenant_id or "default").strip() or "default", f"app-{uuid.uuid4().hex[:10]}", datetime.now(UTC).isoformat()
    with _connect_db(db_path) as conn:
        conn.execute(
            "INSERT INTO career_applications (app_id, tenant_id, company, role, status, notes, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (app_id, tid, company.strip(), role.strip(), status, notes.strip(), now_iso),
        )
        conn.commit()
    return CareerApplicationRecord(app_id=app_id, tenant_id=tid, company=company.strip(), role=role.strip(), status=status, notes=notes.strip(), updated_at=now_iso)


def list_applications(*, tenant_id: str = "default", limit: int = 25, db_path: str | Path | None = None) -> list[CareerApplicationRecord]:
    """List applications strictly scoped to tenant_id ordered by updated_at DESC."""
    tid = (tenant_id or "default").strip() or "default"
    with _connect_db(db_path) as conn:
        rows = conn.execute(
            "SELECT app_id, tenant_id, company, role, status, notes, updated_at FROM career_applications WHERE tenant_id = ? ORDER BY updated_at DESC LIMIT ?",
            (tid, max(1, min(limit, 100))),
        ).fetchall()
    return [CareerApplicationRecord(**dict(row)) for row in rows]


def propose_outreach_draft(*, company: str, role: str, recipient_name: str = "Hiring Manager", highlights: list[str] | None = None, tenant_id: str = "default") -> dict[str, Any]:
    """Return a HITL-gated recruiter outreach draft proposal (never auto-sends)."""
    tid = (tenant_id or "default").strip() or "default"
    hl = ", ".join(h.strip() for h in (highlights or []) if h.strip()) or "ניסיון ב-Python, FastAPI, Kubernetes ו-AI Agents"
    return {
        "ok": True, "company": company, "role": role, "recipient_name": recipient_name, "tenant_id": tid,
        "hitl_required": True, "executed": False, "allow_auto_approve": False,
        "approval_action": "career_outreach_draft", "risk_level": "MEDIUM",
        "draft_message": f"שלום {recipient_name}, אשמח לשוחח על תפקיד {role} ב-{company}. {hl}.",
    }


__all__ = ["DEFAULT_PROFILE_SKILLS", "generate_interview_drill", "list_applications", "match_job_description", "propose_outreach_draft", "track_application"]
