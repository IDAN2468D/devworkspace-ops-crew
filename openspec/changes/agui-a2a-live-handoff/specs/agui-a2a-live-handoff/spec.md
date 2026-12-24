# agui-a2a-live-handoff Specification

## Purpose

Bridges the `A2A v1.0.1` task lifecycle (`services/api_gateway/a2a_router.py`) and the `AG-UI` / `A2UI` SSE Control Plane (`services/api_gateway/ag_ui_router.py`, `web/control-plane/`), exposing live multi-agent handoffs, `mcp_provenance` attribution, and HITL-gated editable `input-required` resumption via `POST /api/v1/ag-ui/a2a/stream`, `POST /api/v1/ag-ui/a2a/tasks/{task_id}/resume`, and MCP tool `#70` (`agui_a2a_handoff_bridge`).

## ADDED Requirements

### Requirement: Unified `AG-UI ↔ A2A` SSE handoff and provenance stream
`POST /api/v1/ag-ui/a2a/stream` SHALL stream Server-Sent Events (`text/event-stream`) containing `RUN_STARTED`, `A2A_HANDOFF`, `MCP_PROVENANCE`, `A2UI_SURFACE_UPDATE`, optional `HITL_INTERRUPT` (when `requires_hitl=true` or risk is `HIGH`/`CRITICAL`), and `RUN_FINISHED`. Every emitted `A2UISurface` MUST pass `sanitize_a2ui_surface()` with zero raw HTML or XSS payloads, and a Kafka event SHALL be published to `agui.a2a.handoff.emitted`.

#### Scenario: High-risk A2A handoff streams provenance and pauses at `input-required`
- **WHEN** `POST /api/v1/ag-ui/a2a/stream` is called with `source_agent="OpsSupervisor"`, `target_agent="IncidentSREAgent"`, `risk_level="HIGH"`, and `requires_hitl=true`
- **THEN** the SSE stream emits `A2A_HANDOFF`, `MCP_PROVENANCE`, a sanitized `A2UI_SURFACE_UPDATE`, and `HITL_INTERRUPT` with `task_id` and `status="input-required"`, and publishes `agui.a2a.handoff.emitted`

#### Scenario: Raw HTML or script injection in handoff metadata is rejected
- **WHEN** `POST /api/v1/ag-ui/a2a/stream` receives `<script>alert(1)</script>` inside handoff labels or metadata
- **THEN** the endpoint rejects the request with HTTP `422` (`INVALID_SURFACE_PAYLOAD`) without emitting an unsafe SSE frame

### Requirement: Editable HITL resumption of `input-required` A2A tasks
`POST /api/v1/ag-ui/a2a/tasks/{task_id}/resume` SHALL allow authorized `developer` or `admin` callers within the matching `tenant_id` to submit `edited_params` and `hitl_approved=true` for a task currently in `input-required` status, transitioning the A2A task to `completed` (or `rejected` when `decision="reject"`), attaching an audit artifact with the sanitized parameter diff, and publishing `agui.a2a.interrupt.resumed`.

#### Scenario: Authorized operator edits params and resumes a paused A2A task
- **WHEN** a `developer` or `admin` in `tenant_id="default"` calls `POST /api/v1/ag-ui/a2a/tasks/{task_id}/resume` with `decision="approve"`, `hitl_approved=true`, and `edited_params={"replicas": 3}` on a task in `input-required`
- **THEN** the endpoint returns HTTP `200` with `status="completed"`, `resumed_task_id=task_id`, `edited_params_applied={"replicas": 3}`, and publishes `agui.a2a.interrupt.resumed`

#### Scenario: Cross-tenant or unapproved resume attempt is blocked
- **WHEN** a caller from a different `tenant_id` calls `resume`, OR a `viewer` role calls `resume`, OR `hitl_approved=false` with `decision="approve"`
- **THEN** cross-tenant returns HTTP `404` (`TASK_NOT_FOUND`), `viewer` returns HTTP `403` (`FORBIDDEN`), and unapproved resume returns HTTP `409` (`HITL_APPROVAL_REQUIRED`)

### Requirement: MCP Tool `#70` (`agui_a2a_handoff_bridge`) contract and RBAC
The MCP server SHALL register tool `#70` (`agui_a2a_handoff_bridge`) supporting `action` in `["inspect_handoffs", "emit_provenance", "propose_resume_draft"]`. `inspect_handoffs` SHALL be Read-Only (`read_only: true`), while `propose_resume_draft` MUST NEVER auto-execute and SHALL return `hitl_required: true`, `executed: false`, and `allow_auto_approve: false` under policy `a2a_interrupt_resume`.

#### Scenario: Inspecting handoffs returns read-only provenance trail
- **WHEN** `agui_a2a_handoff_bridge(action="inspect_handoffs", task_id="task-123", tenant_id="default")` is called
- **THEN** it returns `ok: true`, `read_only: true`, and a structured `handoffs` list with `source_agent`, `target_agent`, `mcp_tools_used`, and `status`

#### Scenario: Proposing a resume draft enforces mandatory HITL gate
- **WHEN** `agui_a2a_handoff_bridge(action="propose_resume_draft", task_id="task-123", edited_params={"replicas": 2})` is called
- **THEN** it returns `ok: true`, `hitl_required: true`, `executed: false`, `allow_auto_approve: false`, and `approval_action: "a2a_interrupt_resume"`

#### Scenario: Unsupported action returns HTTP 400
- **WHEN** `agui_a2a_handoff_bridge(action="force_complete", task_id="task-123")` is called
- **THEN** it returns error code `INVALID_ACTION` (HTTP `400`)
