# daily-memory-digest-and-conflict-inbox Specification

## Purpose

Adds a Daily Memory Digest & Conflict Inbox (`memory_conflict_review`, MCP tool #64) enabling tenant-isolated listing and resolution (`keep_new`, `keep_old`, `forget`) of conflicting consolidated memories via `/memory conflicts` in Telegram, a DOM-only panel in `web/control-plane/`, and Kafka event `memory.conflict.resolved`.

## Requirements

### Requirement: Tenant-isolated conflict listing and resolution
The `conflict_inbox` engine SHALL list open memory conflicts scoped strictly to `tenant_id` and resolve each conflict using one of `keep_new`, `keep_old`, or `forget`, emitting `memory.conflict.resolved` with metadata only.

#### Scenario: Admin resolves a memory conflict by keeping the newer fact
- **WHEN** `POST /memory/conflicts/{conflict_id}/resolve` is called with `decision="keep_new"`, `tenant_id="default"`, `role="admin"`
- **THEN** the older fact is marked superseded, the conflict status becomes `resolved`, and `memory.conflict.resolved` is published

#### Scenario: Cross-tenant conflict resolution is rejected
- **WHEN** a request for `tenant_id="tenant-b"` attempts to resolve a conflict owned by `tenant_id="tenant-a"`
- **THEN** the endpoint returns HTTP `404` and makes zero state mutations

### Requirement: Safe DOM-only Control Plane rendering
The `web/control-plane/memory_conflicts.js` module MUST render conflict cards exclusively with safe DOM APIs (`document.createElement`, `textContent`) and MUST NEVER call `innerHTML` or `insertAdjacentHTML`.

#### Scenario: Conflict card renders untrusted text safely
- **WHEN** a memory fact contains `<script>alert(1)</script>`
- **THEN** the Control Plane panel renders it as inert text via `textContent` without executing script

### Requirement: MCP tool `memory_conflict_review` (#64)
The `mcp_server_service` SHALL expose `memory_conflict_review` supporting `action="list"` (read-only digest) and `action="resolve"` (`admin` required for `forget`).

#### Scenario: Operator fetches open memory conflicts digest via MCP
- **WHEN** `memory_conflict_review(action="list", tenant_id="default")` is called
- **THEN** it returns `ok: true`, `open_count`, and `conflicts`
