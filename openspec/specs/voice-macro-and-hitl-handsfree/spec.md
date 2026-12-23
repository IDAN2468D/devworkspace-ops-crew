# voice-macro-and-hitl-handsfree Specification

## Purpose

Enables hands-free voice execution of context macros and HITL pending action decisions inside `voice_agent`, backed by explicit verbal confirmation (`confirmed=True`), RBAC enforcement, Kafka event `voice.handsfree.executed`, and MCP tool #60 (`voice_dispatch_macro`).

## Requirements

### Requirement: Explicit verbal confirmation gate for voice macro and HITL execution
The `voice_agent` hands-free tools SHALL reject any state-changing macro execution or HITL `approve`/`reject` decision unless `confirmed=True` is explicitly passed after reading back the action summary and risk level.

#### Scenario: Unconfirmed voice macro execution is blocked
- **WHEN** `dispatch_voice_macro(macro_name="focus_mode", confirmed=False)` is called
- **THEN** the tool returns `status: "confirmation_required"`, does NOT execute the macro, and includes a concise Hebrew readback summary

#### Scenario: Confirmed voice macro executes and emits audit event
- **WHEN** `dispatch_voice_macro(macro_name="focus_mode", confirmed=True, role="admin")` is called
- **THEN** the macro runs via `macro_runner`, returns `ok: true`, and publishes `voice.handsfree.executed` with metadata only

### Requirement: Risk-aware voice HITL decision guard
The `decide_voice_hitl` tool MUST verify the actor's `role` (`admin` required for `HIGH`/`CRITICAL`), enforce `confirmed=True`, and require an explicit verbal confirmation phrase (`confirmation_code` or exact `action_id` suffix) for `CRITICAL` actions.

#### Scenario: Non-admin attempts to approve HIGH HITL action by voice
- **WHEN** `decide_voice_hitl(action_id="act-42", decision="approve", risk_level="HIGH", confirmed=True, role="developer")` is called
- **THEN** the tool rejects the request with `error_code: "FORBIDDEN_ROLE"` and leaves the HITL action unchanged

#### Scenario: CRITICAL HITL action without confirmation code is rejected
- **WHEN** `decide_voice_hitl(action_id="act-99", decision="approve", risk_level="CRITICAL", confirmed=True, role="admin", confirmation_code="")` is called
- **THEN** the tool rejects the request with `error_code: "CRITICAL_CONFIRMATION_REQUIRED"`

### Requirement: MCP tool `voice_dispatch_macro` (#60)
The `mcp_server_service` SHALL expose `voice_dispatch_macro` supporting `action="preview"` (read-only) and `action="execute"` (requires `confirmed=True` and `admin` role).

#### Scenario: Operator previews a voice macro via MCP
- **WHEN** `voice_dispatch_macro(action="preview", macro_name="morning_work")` is called
- **THEN** it returns `ok: true`, `dry_run: true`, `steps`, and `voice_readback_he`
