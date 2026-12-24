# pc-focus-guard-and-pomodoro Specification

## Purpose

Adds a governed Deep Work / Pomodoro focus session manager (`pc_focus_session`, MCP tool #61) with `/focus start|status|stop` Telegram commands, non-critical notification muting, allowlist-only distraction app closure on `local_pc_bridge`, and Kafka event `pc.focus.session`.

## Requirements

### Requirement: Bounded focus session lifecycle with duration guard
The `focus_guard_router` SHALL enforce a focus session duration between `5` and `180` minutes, track active session state (`active`, `started_at`, `ends_at`, `muted_non_critical`), and emit `pc.focus.session` on `start` and `stop`.

#### Scenario: Valid focus session starts in dry-run mode
- **WHEN** an HMAC-authenticated request calls `POST /pc/focus/start` with `duration_minutes=50`, `dry_run=True`
- **THEN** the bridge returns `active: true`, `duration_minutes: 50`, `would_close` list, and closes zero live processes

#### Scenario: Out-of-bounds focus duration is rejected
- **WHEN** `POST /pc/focus/start` is called with `duration_minutes=400`
- **THEN** the endpoint returns HTTP `422` without modifying session state

### Requirement: Allowlist-only distraction closure and CRITICAL alert bypass
The focus guard MUST only close processes explicitly listed in `FOCUS_DISTRACTION_ALLOWLIST` (never system processes like `explorer.exe` or `svchost.exe`), and `notification_service` MUST still deliver `CRITICAL` alerts while a focus session is active.

#### Scenario: System process closure is blocked even if requested
- **WHEN** `POST /pc/focus/start` specifies `apps_to_close=["svchost.exe", "discord.exe"]`
- **THEN** `svchost.exe` is rejected as `blocked_non_allowlisted` and only allowlisted entries are evaluated

#### Scenario: CRITICAL alert bypasses focus mute
- **WHEN** a `CRITICAL` alert arrives while a focus session is active
- **THEN** `should_suppress_for_focus(severity="CRITICAL")` returns `False` and the alert is delivered immediately

### Requirement: MCP tool `pc_focus_session` (#61)
The `mcp_server_service` SHALL expose `pc_focus_session` supporting `action` in `("start", "status", "stop")`.

#### Scenario: Operator checks focus status via MCP
- **WHEN** `pc_focus_session(action="status")` is called
- **THEN** it returns `ok: true`, `active`, `remaining_seconds`, and `muted_count`
