# control-plane-live-command-center Specification

## Purpose

Upgrades the `web/control-plane` UI and `api_gateway` with a live, RBAC-governed Command Center exposing real HITL pending approvals, Local PC Bridge health, Read-Only Briefing 2.0 generation, and Context Macro catalog inspection.

## Requirements

### Requirement: Live Command Center aggregated status endpoint
The `api_gateway` SHALL expose `GET /api/v1/control-plane/status` returning pending HITL actions, Local PC Bridge health (with graceful degradation when offline), and available Context Macros.

#### Scenario: Status returns degraded pc_bridge when offline
- **WHEN** `GET /api/v1/control-plane/status` is called while the PC bridge is unreachable
- **THEN** it returns HTTP `200` with `pc_bridge.status: "offline"` and still includes `hitl_pending` and `macros`

### Requirement: RBAC-protected HITL decision endpoint
The `api_gateway` SHALL expose `POST /api/v1/control-plane/hitl/{action_id}/decide` enforcing `developer` or `admin` role and rejecting `viewer` requests with `403`.

#### Scenario: Viewer attempts to approve HITL action from Control Plane
- **WHEN** a `viewer` calls `POST /api/v1/control-plane/hitl/act_123/decide` with `{"decision": "approve"}`
- **THEN** the endpoint returns HTTP `403` without forwarding the decision to `hitl_service`

#### Scenario: Admin approves HITL action from Control Plane
- **WHEN** an `admin` calls `POST /api/v1/control-plane/hitl/act_123/decide` with `{"decision": "approve"}`
- **THEN** the endpoint forwards the decision to `hitl_service` and returns `ok: true`

### Requirement: Read-Only Briefing 2.0 trigger endpoint
The `api_gateway` SHALL expose `POST /api/v1/control-plane/briefing` returning a Read-Only `ProactiveBriefingReport` for `morning` or `drive` mode.

#### Scenario: Generate drive briefing from Control Plane
- **WHEN** `POST /api/v1/control-plane/briefing` is called with `{"mode": "drive"}`
- **THEN** it returns HTTP `200` with `ok: true`, `read_only: true`, and `mode: "drive"`
