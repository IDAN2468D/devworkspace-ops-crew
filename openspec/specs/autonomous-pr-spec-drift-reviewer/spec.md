# autonomous-pr-spec-drift-reviewer Specification

## Purpose

Adds a Read-Only Autonomous PR & Spec-Drift Auto-Reviewer that validates PR changed files against frozen `app/` paths, the 200-line module ceiling, and OpenSpec drift, delivering a concise Hebrew review verdict via Telegram and MCP tool #54 (`review_pr_spec_drift`) without auto-merging.

## Requirements

### Requirement: Deterministic PR policy and spec-drift evaluation
The `scheduler_service` SHALL evaluate changed files and line counts deterministically without shell execution, flagging frozen `app/` edits as `blocked_policy` and `>200 LOC` violations or spec drift as `needs_changes`.

#### Scenario: Block PR touching frozen legacy monolith
- **WHEN** `evaluate_pr_drift` receives `changed_files: ["app/main.py"]`
- **THEN** it returns `verdict: "blocked_policy"`, `auto_merge: false`, and a `CRITICAL` finding for `app/main.py`

#### Scenario: Flag PR with module exceeding 200 lines
- **WHEN** `evaluate_pr_drift` receives `file_line_counts: {"services/foo/bar.py": 245}`
- **THEN** it returns `verdict: "needs_changes"` and a `HIGH` finding referencing `245 > 200`

#### Scenario: Clean compliant PR receives approve recommendation
- **WHEN** `evaluate_pr_drift` receives compliant files under `services/` with `<= 200 LOC` and zero drift
- **THEN** it returns `verdict: "approve"` with `auto_merge: false` and `findings: []`

### Requirement: Read-Only MCP tool `review_pr_spec_drift` (#54)
The `mcp_server_service` SHALL expose `review_pr_spec_drift` as a Read-Only tool accessible to `viewer`, `developer`, and `admin`.

#### Scenario: MCP viewer calls `review_pr_spec_drift`
- **WHEN** `review_pr_spec_drift(pr_ref="IDAN2468D/devworkspace-ops-crew#75", changed_files=["shared/schemas_macro.py"])` is invoked
- **THEN** it returns `ok: true`, `read_only: true`, and a valid `PRDriftReviewReport`
