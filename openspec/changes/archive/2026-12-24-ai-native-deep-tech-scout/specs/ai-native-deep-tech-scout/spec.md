# ai-native-deep-tech-scout Specification

## Purpose

Adds Read-Only AI-native semantic technical search via Exa MCP (`exa_deep_tech_scout`, MCP tool #67) with verified URL citations, bounded result counts (`1..10`), `<untrusted_data>` wrapping, deterministic `OFFLINE_FALLBACK`, `/scout` Telegram command, and Kafka event `mcp.exa.scouted`.

## ADDED Requirements

### Requirement: Bounded semantic tech search with verified citations
The `exa_deep_tech_scout` engine SHALL accept `query` (non-empty, max 400 chars), `max_results` (integer clamped/validated to `1..10`, default `5`), optional `include_domains`, and `tenant_id`, returning structured hits (`title`, `url`, `snippet`, `published_date`) wrapped in `<untrusted_data>`.

#### Scenario: Semantic search returns bounded hits in offline fallback
- **WHEN** `exa_deep_tech_scout(query="FastAPI MCP streamable HTTP 2026", max_results=3)` is called with `OFFLINE_FALLBACK=true`
- **THEN** it returns `ok: true`, `read_only: true`, `len(hits) <= 3`, every hit includes a valid `https://` `url`, and `mcp.exa.scouted` is published

#### Scenario: Out-of-range max_results is rejected
- **WHEN** `exa_deep_tech_scout(query="kubernetes", max_results=50)` is called
- **THEN** validation fails with error code `INVALID_MAX_RESULTS` (HTTP `422`)

### Requirement: Zero secret leakage and RBAC enforcement
The connector MUST read `EXA_API_KEY` strictly from environment variables, NEVER echo credentials in responses or logs, and enforce `shared/rbac_matrix.py` (`403` `FORBIDDEN` on unauthorized roles).

#### Scenario: API key never appears in response or audit event
- **WHEN** `exa_deep_tech_scout` completes a query
- **THEN** the response payload and emitted Kafka event contain zero credential strings
