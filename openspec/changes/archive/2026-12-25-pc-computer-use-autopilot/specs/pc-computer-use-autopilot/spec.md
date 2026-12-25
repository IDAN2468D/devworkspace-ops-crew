# pc-computer-use-autopilot Specification

## Purpose

Upgrades `Local PC Bridge` with a Zero-Trust multi-step Desktop Computer-Use Autopilot (`PCComputerUseAutopilotAgent` #44, MCP #83 `pc_computer_use_autopilot`, HITL `pc_autopilot_execute_plan`, Telegram `/autopilot`) combining bounded Vision planning with per-step Hard Deny-List and Kill Switch enforcement.

## ADDED Requirements

### Requirement: Bounded multi-step Vision-to-Action plan generation
`services/ops_agent_service/pc_autopilot_planner.py` SHALL generate a deterministic desktop plan of `1` to `8` steps from a user goal and screen context wrapped in `<untrusted_data source="pc_screen">`, redact PII from previews, and return `hitl_required=true`, `executed=false`, and `allow_auto_approve=false`.

#### Scenario: Planning a multi-step Notepad task produces a bounded dry-run plan
- **WHEN** `plan_desktop_task(goal="Open Notepad and write meeting summary", window_title="notes.txt - Notepad")` is called
- **THEN** it returns between `1` and `8` structured steps with `dry_run=true`, `hitl_required=true`, `executed=false`, and `approval_action="pc_autopilot_execute_plan"`

### Requirement: Per-step Hard Deny-List, hotkey allowlist, and Kill Switch enforcement
`services/local_pc_bridge/autopilot_executors.py` SHALL default to `dry_run=true` and `PC_AUTOPILOT_LIVE_ENABLED=false`, re-check `check_hard_deny_window` and `validate_gui_window` before every step, reject unsafe hotkeys (`Alt+F4`, `Win+R`, `Ctrl+Alt+Del`), and abort immediately if the Kill Switch is active.

#### Scenario: Switching to a banking window aborts execution mid-plan
- **WHEN** `run_autopilot_plan` encounters an active window titled `"Bank Leumi - Login"` on step `2`
- **THEN** it halts immediately with `status="aborted"`, raises `PermissionError` (`403`), and performs no further clicks or keystrokes

#### Scenario: Disallowed system hotkey is rejected before execution
- **WHEN** a plan step requests `action="hotkey"` with `keys=["win", "r"]`
- **THEN** `autopilot_executors.py` rejects the step with `ValueError` (`400`) without emitting OS input events

### Requirement: MCP Tool `#83` (`pc_computer_use_autopilot`) and CRITICAL HITL gate
The MCP server SHALL register tool `#83` (`pc_computer_use_autopilot`, `82 -> 83`) supporting `plan`, `status`, `propose_execute`, and `abort`, returning `INVALID_ACTION` (`400`) otherwise. `propose_execute` MUST require `admin` role and enforce `CRITICAL` HITL (`allow_auto_approve: false`, `ttl_seconds: 600`).

#### Scenario: Non-admin user cannot propose live autopilot execution
- **WHEN** `pc_computer_use_autopilot(action="propose_execute", plan_id="plan_1", caller_role="viewer")` is called
- **THEN** it returns `ok: false`, `status_code: 403`, and `error_code: "FORBIDDEN"`

### Requirement: Telegram `/autopilot` command routing and error resilience
Telegram `/autopilot` (`autopilot_commands.py`) SHALL support `plan`, `status`, and `abort` subcommands, display step-by-step Hebrew RTL previews with Approve/Reject HITL buttons, and wrap all upstream calls in `try/except`.

#### Scenario: Telegram `/autopilot abort` locks the bridge via Kill Switch
- **WHEN** an `admin` user sends `/autopilot abort` in Telegram
- **THEN** the bot triggers the PC Bridge Kill Switch and confirms execution is halted without exposing raw stack traces
