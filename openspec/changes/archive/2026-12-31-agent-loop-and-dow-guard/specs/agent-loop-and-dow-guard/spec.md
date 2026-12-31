# agent-loop-and-dow-guard Specification

## Purpose

Adds a per-session and per-run behavioral Circuit Breaker (`services/ops_agent_service/loop_guard.py`) and MCP tool `#71` (`agent_loop_dow_guard`) that defends against runaway tool retry loops, bot-to-bot ping-pong cycles, Denial-of-Wallet (DoW) USD spikes, and prompt cache-busting, quarantining offending runs with Prometheus telemetry, Kafka/Telegram alerts (`agent.loop.quarantined`), and strictly HITL-gated quarantine release (`agent_quarantine_release`).

## ADDED Requirements

### Requirement: Duplicate tool-call and bot-to-bot ping-pong loop detection
`AgentLoopGuard` SHALL compute a canonical `SHA-256` fingerprint for each `(tool_name, canonical_args)` invocation within a `run_id`. When the identical fingerprint occurs `>= max_identical_calls` (default `3`), OR when agent handoffs form a ping-pong cycle (`A -> B -> A -> B`), OR when `turn_count > max_turns` (default `12`), the guard SHALL trip with `action="quarantine"`, set the session status to `quarantined`, increment `agent_loop_breaks_total`, and emit `agent.loop.quarantined`.

#### Scenario: Repeated identical MCP tool call trips the loop breaker
- **WHEN** a run invokes `search_specs(query="auth")` 3 consecutive times with identical arguments
- **THEN** `AgentLoopGuard.evaluate_step(...)` returns `action="quarantine"`, `reason="DUPLICATE_TOOL_LOOP"`, `quarantined=true`, increments `agent_loop_breaks_total`, and queues `agent.loop.quarantined`

#### Scenario: Bot-to-bot ping-pong handoff sequence is stopped
- **WHEN** a run records handoffs `OpsSupervisor -> IncidentSREAgent -> OpsSupervisor -> IncidentSREAgent`
- **THEN** `AgentLoopGuard.evaluate_step(...)` returns `action="quarantine"`, `reason="AGENT_PING_PONG_LOOP"`, and blocks further execution for that `run_id`

### Requirement: Per-run USD cap and prompt cache-busting detection
`AgentLoopGuard` SHALL enforce `max_run_usd` (default `0.50` for interactive runs, `0.25` for unattended `cron` runs) and SHALL monitor rolling prompt cache hit ratio. If `run_usd_spent >= max_run_usd`, it SHALL return `action="quarantine"` with `reason="RUN_USD_CAP_EXCEEDED"` and emit `agent.dow.alert`. If `cache_hit_ratio < 0.20` for `>= 4` consecutive turns, it SHALL return `action="warn"` with `reason="PROMPT_CACHE_BUSTING"` and emit `agent.dow.alert`.

#### Scenario: Overnight cron run exceeding USD cap is quarantined
- **WHEN** a `mode="cron"` run accumulates `run_usd_spent=0.26` against `max_run_usd=0.25`
- **THEN** `AgentLoopGuard.evaluate_step(...)` returns `action="quarantine"`, `reason="RUN_USD_CAP_EXCEEDED"`, `quarantined=true`, and emits `agent.dow.alert`

#### Scenario: Persistent prompt cache-busting triggers DoW warning
- **WHEN** a run records 4 consecutive turns with `cache_hit_ratio=0.05` while still under `max_run_usd`
- **THEN** `AgentLoopGuard.evaluate_step(...)` returns `action="warn"`, `reason="PROMPT_CACHE_BUSTING"`, and emits `agent.dow.alert`

### Requirement: MCP Tool `#71` (`agent_loop_dow_guard`) contract, Read-Only reporting, and HITL release
The MCP server SHALL register tool `#71` (`agent_loop_dow_guard`) supporting `action` in `["inspect_session", "weekly_burn_report", "propose_quarantine_release"]`. `inspect_session` and `weekly_burn_report` SHALL be Read-Only (`read_only: true`). `propose_quarantine_release` MUST NEVER auto-release a quarantined run and SHALL return `hitl_required: true`, `executed: false`, `allow_auto_approve: false`, and `approval_action: "agent_quarantine_release"`.

#### Scenario: Weekly burn report returns Read-Only cost breakdown
- **WHEN** `agent_loop_dow_guard(action="weekly_burn_report", tenant_id="default")` is called
- **THEN** it returns `ok: true`, `read_only: true`, `total_usd`, `quarantined_runs`, and `top_burn_agents`

#### Scenario: Quarantine release requires mandatory HITL approval
- **WHEN** `agent_loop_dow_guard(action="propose_quarantine_release", run_id="run-999", reason="Fixed loop prompt")` is called by a `developer` or `admin`
- **THEN** it returns `ok: true`, `hitl_required: true`, `executed: false`, `allow_auto_approve: false`, and `approval_action: "agent_quarantine_release"`

#### Scenario: Unauthorized role or unsupported action is rejected
- **WHEN** a `viewer` calls `propose_quarantine_release` OR any caller passes `action="disable_guard"`
- **THEN** `viewer` receives HTTP `403` (`FORBIDDEN`) and unsupported actions return HTTP `400` (`INVALID_ACTION`)
