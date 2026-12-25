"""Phase 34B MCP Tool #77: career_interview_coach."""

from __future__ import annotations

from typing import Any

from services.ops_agent_service.career_coach import (
    generate_interview_drill,
    list_applications,
    match_job_description,
    propose_outreach_draft,
    track_application,
)
from shared.schemas_phase34_career import ApplicationStatus, InterviewDifficulty

SUPPORTED_CAREER_ACTIONS: frozenset[str] = frozenset({
    "match_job",
    "interview_drill",
    "track_application",
    "list_applications",
    "propose_outreach_draft",
})
_VALID_STATUSES: frozenset[str] = frozenset({"saved", "applied", "interview", "offer", "rejected"})
_VALID_DIFFICULTIES: frozenset[str] = frozenset({"mid", "senior", "staff"})


def career_interview_coach(
    action: str = "match_job",
    job_description: str = "",
    user_skills: list[str] | None = None,
    role_title: str = "Software Engineer",
    company: str = "",
    role: str = "",
    topic: str = "system_design",
    difficulty: str = "senior",
    status: str = "saved",
    notes: str = "",
    recipient_name: str = "Hiring Manager",
    highlights: list[str] | None = None,
    limit: int = 25,
    tenant_id: str = "default",
) -> dict[str, Any]:
    """Score job fit, run interview drills, track tenant applications, or draft HITL outreach."""
    act = (action or "").strip().lower()
    tid = (tenant_id or "default").strip() or "default"
    if act not in SUPPORTED_CAREER_ACTIONS:
        return {
            "ok": False,
            "status_code": 400,
            "error_code": "INVALID_ACTION",
            "supported_actions": sorted(SUPPORTED_CAREER_ACTIONS),
        }
    if act == "match_job":
        if not (job_description or "").strip():
            return {"ok": False, "status_code": 400, "error_code": "EMPTY_JOB_DESCRIPTION"}
        report = match_job_description(
            job_description, user_skills,
            role_title=(role or role_title or "Software Engineer"), company=company, tenant_id=tid,
        )
        return {"ok": True, **report.model_dump(mode="json")}
    if act == "interview_drill":
        diff_key = (difficulty or "senior").strip().lower()
        diff: InterviewDifficulty = diff_key if diff_key in _VALID_DIFFICULTIES else "senior"  # type: ignore[assignment]
        drill = generate_interview_drill(topic=topic, difficulty=diff)
        return {"ok": True, "tenant_id": tid, **drill.model_dump(mode="json")}
    if act == "track_application":
        target_company = (company or "").strip()
        target_role = (role or role_title or "").strip()
        if not target_company or not target_role:
            return {"ok": False, "status_code": 400, "error_code": "MISSING_COMPANY_OR_ROLE"}
        st_key = (status or "saved").strip().lower()
        st: ApplicationStatus = st_key if st_key in _VALID_STATUSES else "saved"  # type: ignore[assignment]
        rec = track_application(company=target_company, role=target_role, status=st, notes=notes, tenant_id=tid)
        return {"ok": True, "application": rec.model_dump(mode="json")}
    if act == "list_applications":
        rows = list_applications(tenant_id=tid, limit=limit)
        return {
            "ok": True,
            "tenant_id": tid,
            "read_only": True,
            "applications": [r.model_dump(mode="json") for r in rows],
        }
    return propose_outreach_draft(
        company=(company or "Company").strip(),
        role=(role or role_title or "Software Engineer").strip(),
        recipient_name=recipient_name,
        highlights=highlights,
        tenant_id=tid,
    )


__all__ = ["SUPPORTED_CAREER_ACTIONS", "career_interview_coach"]
