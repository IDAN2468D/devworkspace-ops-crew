# career-interview-coach-agent Specification

## Purpose

Adds `CareerInterviewCoachAgent` (#39), MCP tool `#77` (`career_interview_coach`), and Telegram `/career` commands for job-fit scoring (`0–100`), tailored CV bullets, technical and System Design interview drills, tenant-isolated job application tracking, and HITL-gated recruiter outreach drafts (`career_outreach_draft`).

## ADDED Requirements

### Requirement: Job-description fit scoring and tailored CV bullet generation
`services/ops_agent_service/career_coach.py` SHALL evaluate a job description wrapped in `<untrusted_data source="job_posting">` against user skills, compute a deterministic `fit_score` (`0–100`), list `matched_skills` and `missing_skills`, and produce grounded `tailored_cv_bullets` without fabricating unstated credentials.

#### Scenario: Matching a Python AI Backend job description computes fit score and gaps
- **WHEN** `match_job_description` is called with a job posting requiring `"Python, FastAPI, Kubernetes, Kafka, Rust"` and user skills `["Python", "FastAPI", "Kubernetes", "Kafka"]`
- **THEN** it returns `fit_score=80`, `matched_skills` containing the 4 matching technologies, `missing_skills=["rust"]`, and grounded Hebrew/English CV bullet suggestions

### Requirement: Technical interview drills and tenant-isolated application pipeline
`services/ops_agent_service/career_coach.py` SHALL generate structured interview questions (`system_design`, `python_backend`, `ai_agents`, `kubernetes`) with evaluation rubrics and key hints, and persist job applications (`company`, `role`, `status`, `tenant_id`) with automatic DB table creation and strict `tenant_id` isolation.

#### Scenario: Generating an AI Agents interview drill returns question and rubric
- **WHEN** `generate_interview_drill(topic="ai_agents", difficulty="senior")` is called
- **THEN** it returns `read_only=true`, a non-empty `question`, at least `3` `rubric_points`, and a `sample_outline`

#### Scenario: Application pipeline isolates records by tenant
- **WHEN** an application for `"Wix / Senior AI Engineer"` is tracked under `tenant_id="default"`
- **THEN** `list_applications(tenant_id="default")` includes it while `list_applications(tenant_id="other")` does not

### Requirement: MCP Tool `#77` (`career_interview_coach`) and HITL outreach gate
The MCP server SHALL register tool `#77` (`career_interview_coach`, `76 -> 77`) supporting `match_job`, `interview_drill`, `track_application`, `list_applications`, and `propose_outreach_draft`, returning `INVALID_ACTION` (`400`) otherwise. `propose_outreach_draft` MUST enforce `hitl_required: true`, `executed: false`, and `allow_auto_approve: false`.

#### Scenario: Proposing recruiter outreach enforces mandatory HITL gate
- **WHEN** `career_interview_coach(action="propose_outreach_draft", company="Wiz", role="AI Engineer", tenant_id="default")` is called
- **THEN** it returns `ok: true`, `hitl_required: true`, `executed: false`, `allow_auto_approve: false`, and `approval_action: "career_outreach_draft"`

#### Scenario: Unsupported MCP action returns HTTP 400
- **WHEN** `career_interview_coach(action="auto_apply_all")` is called
- **THEN** it returns `ok: false`, `status_code: 400`, and `error_code: "INVALID_ACTION"`

### Requirement: Telegram `/career` command routing and error resilience
Telegram `/career` (`career_commands.py`) SHALL support `match`, `interview`, `track`, and `list` subcommands, format concise Hebrew responses, and wrap all upstream calls in `try/except` so errors return a clean user message without crashing the bot.

#### Scenario: Telegram `/career interview` returns a formatted Hebrew drill
- **WHEN** a user sends `/career interview system_design` in Telegram
- **THEN** the bot replies with the interview question, rubric points, and hints without exposing raw stack traces
