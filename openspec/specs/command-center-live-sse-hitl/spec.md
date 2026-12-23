# command-center-live-sse-hitl Specification

## Purpose

Extends `control-plane-live-command-center` with a live Server-Sent Events (SSE) stream, browser-native HITL approve/reject actions, 1-click Macro triggers, and MCP tool #56 (`command_center_snapshot`).

## Requirements

### Requirement: Authenticated SSE telemetry stream
The `api_gateway` SHALL expose `GET /api/v1/command-center/stream` returning `text/event-stream` with periodic heartbeats, service status updates, and pending HITL counts, excluding any secrets or raw clipboard content.

#### Scenario: Client connects to live SSE stream
- **WHEN** an authenticated operator requests `GET /api/v1/command-center/stream?max_events=1`
- **THEN** the response has `Content-Type: text/event-stream` and emits a valid JSON `snapshot` event containing `services`, `pc_bridge_online`, and `pending_hitl_count`

### Requirement: Browser-native HITL approval and rejection
The `api_gateway` SHALL expose `POST /api/v1/command-center/hitl/{action_id}/decision` restricted to `admin` role, forwarding `approve` or `reject` to `hitl_service` and returning the updated action state.

#### Scenario: Non-admin attempts HITL approval from browser
- **WHEN** a `viewer` posts `{ "decision": "approve" }` to `/api/v1/command-center/hitl/act-1/decision`
- **THEN** the gateway rejects with `403 Forbidden` (`forbidden_admin_only`)

#### Scenario: Admin triggers macro from Command Center
- **WHEN** an `admin` posts to `/api/v1/command-center/macros/dev_mode/run` with `{ "dry_run": true }`
- **THEN** the gateway returns `200 OK` with `ok: true` and `status: "dry_run"`

### Requirement: MCP tool `command_center_snapshot` (#56)
The `mcp_server_service` SHALL expose `command_center_snapshot` as a read-only summary tool for agents to inspect live cluster, PC Bridge, and pending HITL counts.

#### Scenario: Agent queries command center snapshot
- **WHEN** `command_center_snapshot()` is called
- **THEN** it returns `ok: true` with `pending_hitl_count`, `pc_bridge_online`, and `active_alerts_count`
