# openspec-drift-gate Specification

## Purpose

Provides a Read-Only OpenSpec drift detection capability exposed via the MCP Gateway and consumed by `SpecDriftAndDocsAgent` to verify changed files against active OpenSpec changes and project Non-Goals.

## Requirements

### Requirement: Read-Only OpenSpec drift analysis tool
The MCP Gateway SHALL expose a Read-Only tool named `check_openspec_drift` accessible to `viewer`, `developer`, and `admin` roles that evaluates changed file paths against active changes under `openspec/changes/` and frozen legacy paths.

#### Scenario: No drift when changed files align with an active OpenSpec change
- **WHEN** `check_openspec_drift` is called with `changed_files` under `services/` and a matching active change exists under `openspec/changes/`
- **THEN** the tool returns `status: "ok"`, `has_drift: false`, `violations: []`, and `missing_spec_updates: []`

#### Scenario: Legacy monolith violation detected
- **WHEN** `check_openspec_drift` is called with any path under `app/`
- **THEN** the tool returns `has_drift: true` and records a `frozen_path_violation` entry referencing the offending `app/` path

#### Scenario: Undocumented service change detected
- **WHEN** `check_openspec_drift` is called with modified files under `services/` or `shared/` and no active change exists under `openspec/changes/` (or no spec files are present in the specified `change_name`)
- **THEN** the tool returns `has_drift: true` and lists the missing OpenSpec artifact paths in `missing_spec_updates`

### Requirement: Path traversal and input safety enforcement
The `check_openspec_drift` tool MUST reject path traversal sequences (`..`), absolute paths outside the repository root, and invalid `change_name` values without executing shell commands.

#### Scenario: Reject path traversal in change_name
- **WHEN** `check_openspec_drift` is called with `change_name: "../secrets"`
- **THEN** the tool returns a structured validation error (`status: "error"`, `error_code: "INVALID_CHANGE_NAME"`) without reading outside `openspec/changes/`

#### Scenario: Untrusted content isolation
- **WHEN** `check_openspec_drift` returns snippets or file paths extracted from repository files
- **THEN** external or user-authored text fields are sanitized and returned in a deterministic JSON schema with no raw secrets or `.env` contents

### Requirement: SpecDriftAndDocsAgent integration
`SpecDriftAndDocsAgent` SHALL be able to evaluate an OpenSpec drift check result and map any detected violations or missing specs into a standard `SpecDriftReport` and optional `spec.drift.detected` event.

#### Scenario: Drift report generated from OpenSpec findings
- **WHEN** the OpenSpec drift bridge receives a drift result with `has_drift: true` and `queue_hitl: false`
- **THEN** it produces a `SpecDriftReport` containing the drifted files and `missing_spec_updates` with a non-empty summary
