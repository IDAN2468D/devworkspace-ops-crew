# local-dev-env-doctor-and-autofix Specification

## Purpose

Adds a read-only Local Dev Environment Doctor (`dev_env_doctor`, MCP tool #63) checking core DevWorkspace ports, `local_pc_bridge` health, and `.env` vs `.env.example` key parity without ever leaking secret values, with `/doctor` Telegram reporting and HITL-gated remediation suggestions.

## Requirements

### Requirement: Secret-safe `.env` parity check
The `dev_doctor_router` SHALL parse key names from `.env.example` and `.env`, report `missing_keys` and `empty_keys` as key names only, and MUST NEVER include any secret value, token, or password substring in the response or Kafka event.

#### Scenario: Missing keys are reported without exposing existing secret values
- **WHEN** `.env.example` defines `JWT_SECRET_KEY` and `NEW_FEATURE_FLAG`, and `.env` defines `JWT_SECRET_KEY=super_secret_value_123` only
- **THEN** `GET /pc/doctor/report` returns `missing_keys: ["NEW_FEATURE_FLAG"]` and the serialized JSON response does NOT contain `super_secret_value_123`

### Requirement: Bounded DevWorkspace port & health diagnostics
The doctor SHALL check only the allowlisted local DevWorkspace ports (`8000`, `8001`, `8080`, `8091`, `8787`) and return per-check status (`pass`, `warn`, `fail`) plus non-executing HITL remediation suggestions (`auto_executed: false`).

#### Scenario: Unavailable port produces fail check with HITL suggestion
- **WHEN** port `8787` is unreachable during a `ports` check
- **THEN** the report marks `pc_bridge_8787` as `fail`, attaches a `remediation_suggestion` with `requires_hitl: true`, and `auto_executed: false`

### Requirement: MCP tool `dev_env_doctor` (#63)
The `mcp_server_service` SHALL expose `dev_env_doctor(scope="all")` supporting `scope` in `("all", "ports", "env", "bridge")` and publishing `dev.doctor.reported`.

#### Scenario: Developer runs full doctor diagnostic via MCP
- **WHEN** `dev_env_doctor(scope="all")` is called
- **THEN** it returns `ok: true`, `overall_status`, `checks`, and `remediation_suggestions`
