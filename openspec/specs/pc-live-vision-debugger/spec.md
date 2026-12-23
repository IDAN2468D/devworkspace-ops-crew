# pc-live-vision-debugger Specification

## Purpose

Adds a HITL-governed Live PC Screen Vision Debugger (`pc_vision_debug`, MCP tool #58) connecting `local_pc_bridge` screen capture, sensitive-window blocking, Gemini Vision diagnosis in `ops_agent_service`, and optional fix handoff to `smart-clipboard-relay`.

## Requirements

### Requirement: Sensitive window privacy block
Before capturing the active window, `local_pc_bridge` MUST inspect the active window title against a sensitive-window deny list (`1Password`, `Bitwarden`, `KeePass`, `Incognito`, `InPrivate`, `.env`) and abort capture if matched.

#### Scenario: Active window is a password manager or private browser
- **WHEN** `pc_vision_debug` runs while the active window title contains `Bitwarden` or `Incognito`
- **THEN** capture is aborted with `error: "sensitive_window_blocked"` and no screenshot bytes are transmitted

### Requirement: Mandatory HITL approval for live screen capture
Live capture (`dry_run=False`) MUST require `admin` role and an approved HITL action before invoking `local_pc_bridge` screenshot capture, and MUST NOT store raw image bytes in Kafka `pc.vision.diagnosed` events.

#### Scenario: Non-admin or unapproved live capture attempt
- **WHEN** `pc_vision_debug(prompt="explain error", dry_run=False)` is called without `hitl_approved=True`
- **THEN** the tool returns `status: "hitl_required"` and enqueues a confirmation request without capturing the screen

#### Scenario: Dry-run vision diagnosis returns structured fix
- **WHEN** `pc_vision_debug(prompt="explain terminal error", dry_run=True)` is called by an `admin`
- **THEN** it returns `ok: true`, `status: "dry_run"`, `summary`, and `suggested_fix` with zero secret leakage
