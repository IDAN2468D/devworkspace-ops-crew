"""Phase 34B shared Pydantic schemas for Career & Interview Coach Agent (#39, MCP #77)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

InterviewTopic = Literal["system_design", "python_backend", "ai_agents", "kubernetes"]
InterviewDifficulty = Literal["mid", "senior", "staff"]
ApplicationStatus = Literal["saved", "applied", "interview", "offer", "rejected"]


class JobMatchRequest(BaseModel):
    job_description: str = Field(..., min_length=1, max_length=25000)
    user_skills: list[str] = Field(default_factory=list)
    role_title: str = Field(default="Software Engineer", max_length=120)
    company: str = Field(default="", max_length=120)
    tenant_id: str = Field(default="default", min_length=1, max_length=64)


class JobMatchReport(BaseModel):
    role_title: str
    company: str = ""
    tenant_id: str = "default"
    fit_score: int = Field(..., ge=0, le=100)
    matched_skills: list[str] = Field(default_factory=list)
    missing_skills: list[str] = Field(default_factory=list)
    tailored_cv_bullets: list[str] = Field(default_factory=list)
    isolated_posting: str = ""
    summary_he: str = ""
    read_only: bool = True


class InterviewDrillQuestion(BaseModel):
    topic: InterviewTopic
    difficulty: InterviewDifficulty = "senior"
    question: str
    rubric_points: list[str] = Field(default_factory=list)
    sample_outline: list[str] = Field(default_factory=list)
    hints_he: list[str] = Field(default_factory=list)
    read_only: bool = True


class CareerApplicationRecord(BaseModel):
    app_id: str = ""
    tenant_id: str = "default"
    company: str = Field(..., min_length=1, max_length=120)
    role: str = Field(..., min_length=1, max_length=120)
    status: ApplicationStatus = "saved"
    notes: str = Field(default="", max_length=500)
    updated_at: str = ""


class CareerOutreachDraftRequest(BaseModel):
    company: str = Field(..., min_length=1, max_length=120)
    role: str = Field(..., min_length=1, max_length=120)
    recipient_name: str = Field(default="Hiring Manager", max_length=120)
    highlights: list[str] = Field(default_factory=list)
    tenant_id: str = Field(default="default", min_length=1, max_length=64)


__all__ = [
    "ApplicationStatus",
    "CareerApplicationRecord",
    "CareerOutreachDraftRequest",
    "InterviewDifficulty",
    "InterviewDrillQuestion",
    "InterviewTopic",
    "JobMatchReport",
    "JobMatchRequest",
]
