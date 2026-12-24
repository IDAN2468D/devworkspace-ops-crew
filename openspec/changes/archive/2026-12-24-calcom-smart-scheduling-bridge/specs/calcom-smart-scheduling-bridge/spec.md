# calcom-smart-scheduling-bridge Specification

## Purpose

Integrates `devworkspace-ops-crew` with Cal.com MCP (`calcom_scheduling_bridge`, MCP tool #68) providing Read-Only slot availability (`action="slots"`), strictly HITL-gated booking/rescheduling drafts (`action="book"` / `"reschedule"` with `hitl_required=True`, `booked=False`), PII redaction, `/cal` Telegram commands, and Kafka event `mcp.calcom.booking.requested`.

## ADDED Requirements

### Requirement: Read-Only availability lookup (`action="slots"`)
The `calcom_scheduling_bridge` tool SHALL support `action="slots"` for a given `date_from`, `date_to`, `event_type_slug`, and `tenant_id`, returning available ISO-8601 UTC slots with `read_only: true` and zero external mutations.

#### Scenario: Authorized user checks available slots
- **WHEN** `calcom_scheduling_bridge(action="slots", date_from="2026-12-25", date_to="2026-12-27")` is called with `OFFLINE_FALLBACK=true`
- **THEN** it returns `ok: true`, `read_only: true`, and a non-empty `slots` list

### Requirement: Mandatory HITL gate for booking and rescheduling
The tool MUST NEVER auto-confirm external bookings: when `action="book"` or `action="reschedule"` is invoked, it SHALL create a pending HITL approval request (`allow_auto_approve: false`), redact attendee email/phone from Kafka audit events, and return `ok: true`, `hitl_required: true`, `booked: false`, and `approval_action: "calcom_book_meeting"`.

#### Scenario: Booking request stops at HITL gate
- **WHEN** `calcom_scheduling_bridge(action="book", slot_start="2026-12-25T10:00:00Z", attendee_name="Dana", attendee_email="dana@example.com")` is called
- **THEN** it returns `ok: true`, `hitl_required: true`, `booked: false`, publishes a PII-stripped event to `mcp.calcom.booking.requested`, and does not invoke live booking write endpoints

#### Scenario: Invalid action returns 400
- **WHEN** `calcom_scheduling_bridge(action="delete_all")` is called
- **THEN** it returns error code `INVALID_ACTION` (HTTP `400`)

### Requirement: RBAC enforcement
The `mcp_server_service` MUST enforce `shared/rbac_matrix.py` permissions for `calcom_scheduling_bridge`, returning `403` (`FORBIDDEN`) for unauthorized roles.

#### Scenario: Unauthorized role is blocked
- **WHEN** a caller without required role invokes `calcom_scheduling_bridge(action="book", ...)`
- **THEN** the gateway returns `403` (`FORBIDDEN`)
