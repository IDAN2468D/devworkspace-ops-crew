# smart-routines-context-macros Specification

## Purpose

Adds a governed Smart Routines & Context Macros engine (`/macro list | preview <name> | run <name>`) that chains allowlisted PC, Android, and read-only context steps in a single command, enforces admin RBAC and HITL gates, publishes `macro.executed` audit events, and exposes a read-only MCP preview tool (`preview_context_macro`).

## Requirements

### Requirement: Built-in and configurable context macros catalog
The `notification_service` SHALL provide a deterministic catalog of built-in context macros (`work`, `focus`, `drive`, `dev_review`, `chill`) and support optional JSON overrides via `MACRO_CATALOG_JSON`, strictly restricted to the allowlisted step kinds (`pc_open`, `pc_status`, `phone_open`, `weather`, `il_transit`).

#### Scenario: List built-in context macros
- **WHEN** a user sends `/macro list`
- **THEN** the handler returns `ok: true` with all configured macro names, descriptions, and step counts without executing any external action

#### Scenario: Reject unsupported step kind in custom macro JSON
- **WHEN** `MACRO_CATALOG_JSON` contains a macro step with `kind: "shell_exec"`
- **THEN** the catalog loader rejects the invalid macro definition via Pydantic validation without loading it

### Requirement: Safe dry-run preview via Telegram and Read-Only MCP tool
The system SHALL support previewing any named macro in `dry_run` mode via `/macro preview <name>` and via the read-only MCP Gateway tool `preview_context_macro` (accessible to `viewer`, `developer`, and `admin`), returning all steps, risk classifications, and allowlist validation status with zero side effects.

#### Scenario: Preview macro in Telegram without executing steps
- **WHEN** a user sends `/macro preview work`
- **THEN** the handler returns `ok: true`, `mode: "dry_run"`, and the ordered list of steps for `work` without invoking PC, Android, or HITL bridges

#### Scenario: Preview macro via MCP tool `preview_context_macro`
- **WHEN** an MCP client with role `viewer` calls `preview_context_macro` with `macro_name: "drive"`
- **THEN** the tool returns `ok: true`, `mode: "dry_run"`, and the validated steps for `drive` without performing any state-changing operation

#### Scenario: Preview unknown macro returns structured error
- **WHEN** a user sends `/macro preview nonexistent` or calls `preview_context_macro` with `macro_name: "nonexistent"`
- **THEN** the system returns `ok: false` with `error: "macro_not_found"` and lists available macro names

### Requirement: Admin-governed macro execution with Allowlist, HITL, and Kafka audit
The `notification_service` SHALL enforce `admin` RBAC for `/macro run <name>`, validate every `pc_open` and `phone_open` target against the active allowlists, route `pc_open` steps through the HITL `MEDIUM` approval queue, execute `phone_open` via the Android bridge (or Deep-Link fallback), and publish a `macro.executed` event to Kafka.

#### Scenario: Non-admin user attempts to execute a macro
- **WHEN** a Telegram user with `viewer` role sends `/macro run work`
- **THEN** the handler rejects the request with `status_code: 403` (`forbidden_admin_only`) and executes zero steps

#### Scenario: Admin runs a multi-device macro with HITL and Android bridge
- **WHEN** an `admin` user sends `/macro run chill`
- **THEN** the runner queues the `pc_open(spotify)` step via HITL (`pending_hitl`), dispatches `phone_open(youtube)` via the Android bridge (or Deep-Link fallback), publishes `macro.executed`, and returns a structured `MacroRunReport`

#### Scenario: Block macro step targeting a non-allowlisted application
- **WHEN** a custom macro attempts to run `pc_open` for `"cmd"` or `phone_open` for `"bank_app"`
- **THEN** the runner marks that step as `blocked` (`app_not_allowed`) without invoking the PC or Android bridge
