# notebooklm-v2-workspace-actions Specification

## Purpose

Extends the NotebookLM MCP integration (`notebooklm_workspace_actions`, MCP tool #69) with Read-Only notebook listing (`/nb list`) and strictly HITL-gated workspace actions: adding `https://` sources (`/nb add`), requesting Audio Overview generation (`/nb audio`), and saving notes (`/nb note`), with PII redaction, `<untrusted_data>` wrapping, deterministic `OFFLINE_FALLBACK`, and Kafka event `mcp.notebooklm.action.requested`.

## ADDED Requirements

### Requirement: Read-Only notebook listing (`action="list"`)
The `notebooklm_workspace_actions` tool SHALL support `action="list"` for a given `tenant_id`, returning normalized notebook summaries (`notebook_id`, `title`, `source_count`) with `read_only: true`, wrapping untrusted titles in `<untrusted_data>`, and falling back deterministically when `OFFLINE_FALLBACK=true`.

#### Scenario: User lists NotebookLM notebooks
- **WHEN** `notebooklm_workspace_actions(action="list", tenant_id="default")` is called with `OFFLINE_FALLBACK=true`
- **THEN** it returns `ok: true`, `read_only: true`, and a non-empty `notebooks` list with `notebook_id`, `title`, and `source_count`

### Requirement: Mandatory HITL gate for `add_source`, `audio`, and `note` actions
The tool MUST NEVER execute mutating NotebookLM actions automatically. For `add_source`, `audio`, and `note`, it SHALL strip PII and secrets, publish a PII-stripped event to `mcp.notebooklm.action.requested`, and return `ok: true`, `hitl_required: true`, `executed: false`, `allow_auto_approve: false`, and an `approval_id`.

#### Scenario: Adding a source URL stops at HITL gate
- **WHEN** `notebooklm_workspace_actions(action="add_source", notebook_id="nb-1", source_url="https://fastapi.tiangolo.com/tutorial/")` is called
- **THEN** it returns `ok: true`, `hitl_required: true`, `executed: false`, `approval_action: "notebooklm_add_source"`, and publishes `mcp.notebooklm.action.requested`

#### Scenario: Audio Overview and Note requests require HITL approval
- **WHEN** `notebooklm_workspace_actions(action="audio", notebook_id="nb-1")` or `notebooklm_workspace_actions(action="note", notebook_id="nb-1", note_text="Key architecture decision")` is called
- **THEN** each call returns `ok: true`, `hitl_required: true`, `executed: false`, and `allow_auto_approve: false`

### Requirement: Input validation for mutating NotebookLM actions
The tool SHALL validate strictly `https://` URLs for `add_source`, non-empty `notebook_id` for `audio`, and non-empty text of at most 1000 characters for `note`, rejecting invalid URLs with HTTP `422` (`INVALID_SOURCE_URL`).

#### Scenario: Non-HTTPS source URL is rejected with 422
- **WHEN** `notebooklm_workspace_actions(action="add_source", notebook_id="nb-1", source_url="javascript:alert(1)")` is called
- **THEN** it returns error code `INVALID_SOURCE_URL` (HTTP `422`) without queuing a HITL action

### Requirement: Invalid action handling and RBAC enforcement
The tool SHALL return error code `INVALID_ACTION` (HTTP `400`) on unsupported actions (such as `delete_notebook`) and MUST enforce `shared/rbac_matrix.py` permissions (`403` `FORBIDDEN` for unauthorized roles).

#### Scenario: Unsupported destructive action is rejected
- **WHEN** `notebooklm_workspace_actions(action="delete_notebook", notebook_id="nb-1")` is called
- **THEN** it returns error code `INVALID_ACTION` (HTTP `400`)
