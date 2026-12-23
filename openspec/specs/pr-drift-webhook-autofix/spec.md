# pr-drift-webhook-autofix Specification

## Purpose

Upgrades `autonomous-pr-spec-drift-reviewer` from scheduled polling to real-time GitHub `pull_request` webhook evaluation with idempotent PR comment formatting, HITL-gated OpenSpec delta autofix suggestions, Kafka audit event `pr.drift.webhook.evaluated`, and MCP tool #55 (`pr_drift_autofix_suggest`).

## Requirements

### Requirement: Real-time GitHub PR webhook trigger with HMAC and deduplication
The `api_gateway` GitHub webhook handler SHALL verify `X-Hub-Signature-256`, filter `pull_request` actions (`opened`, `synchronize`, `reopened`), deduplicate by `(repo, pr_number, head_sha)`, and invoke `pr_drift_autofix`.

#### Scenario: Duplicate webhook delivery for same head SHA
- **WHEN** GitHub redelivers a `pull_request` webhook with an already-processed `(repo, pr_number, head_sha)`
- **THEN** the handler returns `200 OK` with `status: "duplicate_ignored"` without re-posting a PR comment

#### Scenario: Invalid HMAC signature on webhook
- **WHEN** a request arrives at `/webhooks/github` with a missing or invalid `X-Hub-Signature-256`
- **THEN** the gateway rejects the request with `401 Unauthorized` (`invalid_signature`)

### Requirement: Idempotent PR comment formatting and HITL autofix suggestion
The `pr_drift_autofix` engine MUST embed a deterministic HTML marker (`<!-- openspec-drift-bot -->`) so repeated pushes update a single comment, and MUST require HITL approval before posting external comments or applying spec deltas when `dry_run=False`.

#### Scenario: Drift detected generates structured spec delta proposal
- **WHEN** `pr_drift_autofix_suggest(pr_number=78, changed_files=[...], dry_run=True)` detects uncovered service changes
- **THEN** it returns `ok: true`, `has_drift: true`, a Markdown comment containing `<!-- openspec-drift-bot -->`, and a proposed `spec.md` delta snippet without mutating GitHub

### Requirement: MCP tool `pr_drift_autofix_suggest` (#55)
The `mcp_server_service` SHALL expose `pr_drift_autofix_suggest` governed by `shared/rbac_matrix.py` (`operator`/`admin` for dry-run preview; `admin` + HITL for live comment posting).

#### Scenario: Non-admin attempts live PR comment posting
- **WHEN** a `viewer` calls `pr_drift_autofix_suggest(..., post_comment=True)`
- **THEN** the tool rejects with `status_code: 403` (`forbidden`)
