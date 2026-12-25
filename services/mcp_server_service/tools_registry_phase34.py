"""Phase 34A & 34B MCP tool specs: #76 contract_redline_audit & #77 career_interview_coach (75 -> 77)."""

from typing import Any

from services.mcp_server_service.tools_career import career_interview_coach
from services.mcp_server_service.tools_contract import contract_redline_audit

_ALL_ROLES: tuple[str, ...] = ("viewer", "operator", "developer", "admin")

PHASE34_TOOL_SPECS: dict[str, dict[str, Any]] = {
    "contract_redline_audit": {
        "fn": contract_redline_audit,
        "description": (
            "Contract Legal Redline Agent (#38): audit Hebrew/English contracts (`audit_text`), "
            "extract renewal/notice deadlines (`extract_deadlines`), or propose HITL-gated counter-clauses "
            "(`propose_counter_draft`, risk=HIGH, allow_auto_approve=false). Always includes legal disclaimer."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["audit_text", "extract_deadlines", "propose_counter_draft"],
                    "default": "audit_text",
                },
                "contract_text": {"type": "string", "default": "", "maxLength": 50000},
                "contract_title": {"type": "string", "default": "Untitled Contract", "maxLength": 160},
                "clauses": {"type": "array", "items": {"type": "string"}, "default": []},
                "tenant_id": {"type": "string", "default": "default", "maxLength": 64},
            },
            "required": ["action"],
        },
        "required_roles": _ALL_ROLES,
    },
    "career_interview_coach": {
        "fn": career_interview_coach,
        "description": (
            "Career & Interview Coach Agent (#39): score job fit 0-100 (`match_job`), "
            "generate technical interview drills (`interview_drill`), track tenant-isolated job applications "
            "(`track_application`, `list_applications`), or propose HITL recruiter outreach drafts "
            "(`propose_outreach_draft`, risk=MEDIUM, allow_auto_approve=false)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": [
                        "match_job",
                        "interview_drill",
                        "track_application",
                        "list_applications",
                        "propose_outreach_draft",
                    ],
                    "default": "match_job",
                },
                "job_description": {"type": "string", "default": "", "maxLength": 25000},
                "user_skills": {"type": ["array", "null"], "items": {"type": "string"}, "default": None},
                "role_title": {"type": "string", "default": "Software Engineer", "maxLength": 120},
                "company": {"type": "string", "default": "", "maxLength": 120},
                "role": {"type": "string", "default": "", "maxLength": 120},
                "topic": {
                    "type": "string",
                    "enum": ["system_design", "python_backend", "ai_agents", "kubernetes"],
                    "default": "system_design",
                },
                "difficulty": {"type": "string", "enum": ["mid", "senior", "staff"], "default": "senior"},
                "status": {"type": "string", "enum": ["saved", "applied", "interview", "offer", "rejected"], "default": "saved"},
                "notes": {"type": "string", "default": "", "maxLength": 500},
                "recipient_name": {"type": "string", "default": "Hiring Manager", "maxLength": 120},
                "highlights": {"type": "array", "items": {"type": "string"}, "default": []},
                "limit": {"type": "integer", "default": 25, "minimum": 1, "maximum": 100},
                "tenant_id": {"type": "string", "default": "default", "maxLength": 64},
            },
            "required": ["action"],
        },
        "required_roles": _ALL_ROLES,
    },
}

__all__ = ["PHASE34_TOOL_SPECS"]
