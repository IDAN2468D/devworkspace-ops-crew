# pc-health-watchdog-alerts Specification

## Purpose

Adds a proactive PC & Bridge Health Watchdog (`pc_health_watchdog`, MCP tool #59) monitoring bounded `psutil` CPU/RAM/Disk telemetry and `local_pc_bridge` online/offline transitions with alert cooldown deduplication, `/pchealth` Telegram status, and Kafka event `pc.health.alert`.

## Requirements

### Requirement: Bounded telemetry and threshold alert evaluation with cooldown
The `pc_health_watchdog` engine SHALL evaluate `cpu_percent`, `ram_percent`, and `disk_percent` against configurable thresholds (defaults: CPU `90%`, RAM `88%`, Disk `92%`) and enforce a `900s` per-alert-type cooldown to prevent Telegram alert storms.

#### Scenario: RAM spikes above threshold triggers alert once within cooldown
- **WHEN** `evaluate_pc_health` receives two consecutive snapshots with `ram_percent=94.0` within `60s`
- **THEN** the first snapshot emits a `high_ram` alert and publishes `pc.health.alert`, and the second snapshot returns `suppressed_by_cooldown: true`

#### Scenario: Bridge transitions from online to offline
- **WHEN** `local_pc_bridge` fails health polling after previously being `online`
- **THEN** the watchdog emits a `bridge_offline` alert once and switches tracked state to `offline`

### Requirement: Zero-secret process telemetry
The `GET /pc/health/metrics` endpoint MUST cap process scanning and expose only `(pid, name, memory_percent)` for top 5 processes, NEVER exposing `cmdline` or environment variables.

#### Scenario: Metrics endpoint returns sanitized process summary
- **WHEN** an HMAC-authenticated request calls `GET /pc/health/metrics`
- **THEN** the response contains at most 5 entries in `top_processes` and none include `cmdline` or `environ` keys

### Requirement: MCP tool `pc_health_watchdog` (#59)
The `mcp_server_service` SHALL expose `pc_health_watchdog` returning current PC metrics, bridge state, and active alert status.

#### Scenario: Operator inspects PC health via MCP
- **WHEN** `pc_health_watchdog(action="status")` is called
- **THEN** it returns `ok: true`, `bridge_online`, `cpu_percent`, `ram_percent`, and `alerts`
