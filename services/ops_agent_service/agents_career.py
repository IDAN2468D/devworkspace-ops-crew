"""Phase 34B: Specialist Agent #39 — CareerInterviewCoachAgent."""

from __future__ import annotations

import json
from collections.abc import Callable

from agno.agent import Agent
from agno.models.google import Gemini

from services.ops_agent_service.career_coach import (
    generate_interview_drill,
    list_applications,
    match_job_description,
    propose_outreach_draft,
    track_application,
)
from services.ops_agent_service.guardrails import UNTRUSTED_DATA_SYSTEM_RULE
from shared.schemas_phase34_career import ApplicationStatus, InterviewDifficulty

CAREER_DOMAIN_KEYWORDS: tuple[str, ...] = (
    "קריירה", "משרה", "משרות", "ראיון", "ראיונות", "קורות חיים", "מגייס",
    "התאמה למשרה", "מעקב מועמדות", "career", "job match", "interview",
    "system design", " cv ", "resume", "recruiter", "outreach", "/career",
)


def career_match_job_tool(job_description: str, user_skills: list[str] | None = None, role_title: str = "Software Engineer", company: str = "", tenant_id: str = "default") -> str:
    """Read-Only: score job fit (0-100) and generate grounded CV bullets."""
    report = match_job_description(job_description, user_skills, role_title=role_title, company=company, tenant_id=tenant_id)
    return json.dumps(report.model_dump(mode="json"), ensure_ascii=False)


def career_interview_drill_tool(topic: str = "system_design", difficulty: InterviewDifficulty = "senior") -> str:
    """Read-Only: generate an interview question, rubric points, and sample outline."""
    return json.dumps(generate_interview_drill(topic=topic, difficulty=difficulty).model_dump(mode="json"), ensure_ascii=False)


def career_track_application_tool(company: str, role: str, status: ApplicationStatus = "saved", notes: str = "", tenant_id: str = "default") -> str:
    """Track a job application inside the tenant-isolated pipeline."""
    rec = track_application(company=company, role=role, status=status, notes=notes, tenant_id=tenant_id)
    return json.dumps(rec.model_dump(mode="json"), ensure_ascii=False)


def career_list_applications_tool(tenant_id: str = "default") -> str:
    """Read-Only: list tracked applications for a tenant."""
    return json.dumps([r.model_dump(mode="json") for r in list_applications(tenant_id=tenant_id)], ensure_ascii=False)


def career_outreach_draft_tool(company: str, role: str, recipient_name: str = "Hiring Manager", highlights: list[str] | None = None, tenant_id: str = "default") -> str:
    """HITL-gated: propose a recruiter outreach draft (never auto-sends)."""
    return json.dumps(
        propose_outreach_draft(company=company, role=role, recipient_name=recipient_name, highlights=highlights, tenant_id=tenant_id),
        ensure_ascii=False,
    )


def build_career_coach_agent(model: Gemini) -> Agent:
    """Build specialist agent #39: CareerInterviewCoachAgent."""
    return Agent(
        name="CareerInterviewCoachAgent",
        role="Career, CV-tailoring, and technical interview coach",
        model=model,
        tools=[
            career_match_job_tool,
            career_interview_drill_tool,
            career_track_application_tool,
            career_list_applications_tool,
            career_outreach_draft_tool,
        ],
        instructions=[
            "Score job postings (0-100) strictly against verified user skills — NEVER fabricate experience.",
            "Run structured technical interview drills (system_design, python_backend, ai_agents, kubernetes).",
            "Maintain tenant-isolated application tracking and require HITL (career_outreach_draft) for outbound messages.",
            UNTRUSTED_DATA_SYSTEM_RULE,
            "Respond concisely in Hebrew with clear bullet structure.",
        ],
        markdown=True,
    )


def build_career_domain_agents(domain: str, make_model: Callable[[], Gemini]) -> list[Agent]:
    """Return CareerInterviewCoachAgent when domain_router selects 'personal'."""
    return [build_career_coach_agent(make_model())] if domain == "personal" else []


__all__ = [
    "CAREER_DOMAIN_KEYWORDS",
    "build_career_coach_agent",
    "build_career_domain_agents",
    "career_interview_drill_tool",
    "career_list_applications_tool",
    "career_match_job_tool",
    "career_outreach_draft_tool",
    "career_track_application_tool",
]
