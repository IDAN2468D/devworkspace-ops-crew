# notebooklm-deep-research-bridge Specification

## Purpose

Connects `devworkspace-ops-crew` to NotebookLM MCP in Read-Only mode (`notebooklm_research_query`, MCP tool #66) with grounded source citations, `<untrusted_data>` isolation, PII redaction, deterministic `OFFLINE_FALLBACK`, `/nb ask` Telegram command, and Kafka event `mcp.notebooklm.queried`.

## ADDED Requirements

### Requirement: Read-Only NotebookLM query with grounded citations and offline fallback
The `notebooklm_research_query` engine SHALL accept `query` (non-empty string, max 500 chars), optional `notebook_id`, and `tenant_id`, return grounded `answer` with `citations` (`source_title`, `excerpt`), wrap external text in `<untrusted_data>`, and fall back to a deterministic offline response when `MCP_NOTEBOOKLM_URL` is unset and `OFFLINE_FALLBACK=true`.

#### Scenario: Authorized user queries NotebookLM via MCP #66
- **WHEN** `notebooklm_research_query(query="Explain OpenSpec human gate", tenant_id="default")` is called with `OFFLINE_FALLBACK=true`
- **THEN** it returns `ok: true`, `read_only: true`, `wrapped_untrusted: true`, non-empty `answer`, `citations` list, and publishes a PII-stripped event to `mcp.notebooklm.queried`

#### Scenario: Empty query is rejected with 422
- **WHEN** `notebooklm_research_query(query="   ")` is called
- **THEN** it returns error code `INVALID_QUERY` (HTTP `422`) without invoking external MCP endpoints

### Requirement: PII redaction and RBAC enforcement
The tool MUST redact raw Israeli IDs, PANs, and API tokens from logged metadata and Kafka payloads, and MUST enforce `shared/rbac_matrix.py` permissions (`403` `FORBIDDEN` on unauthorized roles).

#### Scenario: Unauthorized role receives 403
- **WHEN** an unauthorized role invokes `notebooklm_research_query`
- **THEN** the gateway rejects the call with `403` (`FORBIDDEN`)
