# pc-computer-use-vision-v2 Specification

## Purpose

Upgrades the Desktop Computer-Use Autopilot (`Local PC Bridge`, planner, and Telegram HTML card) with Vision-guided clicking (`vision_click`), Hebrew/Unicode clipboard-backed typing with guaranteed restoration, bounded `right_click`/`drag` mouse actions, safe public `https://` browser launch (`open_url`) with expanded safe hotkeys, and a bounded `Observe → Act → Verify` loop with pre/post-step Hard Deny-List and Kill Switch enforcement.

## Requirements

### Requirement: Vision-Guided UI Element Click (`vision_click`)
The Desktop Autopilot executor SHALL support a `vision_click` action that captures a bounded PII-redacted screenshot (`<= 1280x720`, `<= 512KB`), resolves target `(x, y)` coordinates from `target_description` via a Vision locator (or deterministic offline mock), and rejects execution if `confidence < 0.75` or coordinates fall outside the allowlisted active window.

#### Scenario: High-confidence vision click succeeds inside allowlisted window
- **WHEN** `run_autopilot_plan` executes a `vision_click` step with `target_description="Search bar"` on an allowlisted `Chrome` window and the locator returns `(420, 140)` with `confidence=0.92`
- **THEN** the executor clamps `(420, 140)` inside the foreground window bounds, performs the click, and records `vision_confidence: 0.92` in `step_results`.

#### Scenario: Low-confidence vision click aborts safely
- **WHEN** the Vision locator returns `confidence=0.45` (`< 0.75`) for a `vision_click` step
- **THEN** execution aborts with HTTP `422` (`VISION_LOW_CONFIDENCE`) without emitting any mouse input.

### Requirement: Unicode/Hebrew Typing and Advanced Mouse Actions (`right_click`, `drag`)
`AUTOPILOT_ALLOWED_ACTIONS` SHALL include `right_click` and `drag` (validated with `end_x`, `end_y` within screen and foreground window bounds), and live `type_text` SHALL support Hebrew and Unicode strings via transient clipboard paste (`Ctrl+V` with original clipboard restoration) while preserving PII redaction in logs and previews.

#### Scenario: Hebrew text is typed cleanly without ASCII loss
- **WHEN** a live `type_text` step receives Hebrew text `"שלום מפאזה 37"` targeting `Notepad`
- **THEN** the executor uses clipboard-backed paste (`Ctrl+V`), restores the previous clipboard value, and redacts any PII entities in `text_preview`.

#### Scenario: Right-click and drag remain strictly bounded
- **WHEN** `run_autopilot_plan` receives a `drag` step with `(x=200, y=200, end_x=500, end_y=300)` or a `right_click` step on an allowlisted window
- **THEN** both start and end coordinates are validated inside the foreground window before emitting live mouse events.

### Requirement: Safe Browser URL Launch (`open_url`) and Expanded Safe Hotkeys
`AUTOPILOT_ALLOWED_ACTIONS` SHALL support `open_url` restricted strictly to `https://` public URLs (blocking `file://`, loopback/private IPs, and `HARD_DENY_WINDOW_TOKENS` financial or auth domains), and `AUTOPILOT_SAFE_HOTKEYS` SHALL add `ctrl+l`, `ctrl+t`, `ctrl+w`, `ctrl+shift+p`, and `f5` while keeping `alt+f4`, `win+r`, and `ctrl+alt+del` denied.

#### Scenario: Safe HTTPS URL and browser hotkeys are accepted
- **WHEN** a plan contains `open_url` with `url="https://github.com"` followed by `hotkey` `["ctrl", "l"]` or `["ctrl", "shift", "p"]`
- **THEN** schema validation and executor guards accept both steps and launch the URL with `shell=False`.

#### Scenario: Unsafe URL or denied hotkey is rejected
- **WHEN** a step supplies `url="file:///C:/Windows/win.ini"`, `url="http://127.0.0.1:8787"`, `url="https://bankleumi.co.il"`, or hotkey `["alt", "f4"]`
- **THEN** validation fails with HTTP `400` or `403` (`UNSAFE_URL` / `HARD_DENY`) before any execution occurs.

### Requirement: Bounded Observe-Act-Verify Loop and Rich Telegram HTML Card
`run_autopilot_plan` SHALL enforce a bounded `Observe → Act → Verify` loop (`1..8` steps, `max_retries_per_step <= 1`, wall-clock budget `<= 30s`) checking the Hard Deny-List, Kill Switch, and allowlist before and after each step, and `telegram_formatter.py` SHALL render the execution result as an escaped HTML summary card (`parse_mode="HTML"`).

#### Scenario: Post-step verification detects window switch to denied app
- **WHEN** step 1 completes and the foreground window changes to `"Bank Leumi - Login"` before step 2
- **THEN** the loop aborts immediately with HTTP `403` (`active_window:hard_deny:bank`), sets `aborted_step=2`, and emits zero further inputs.

#### Scenario: Successful execution renders rich HTML card in Telegram
- **WHEN** an approved `pc_autopilot_execute_plan` finishes with `steps_completed=3` and `executed=True`
- **THEN** `format_hitl_decision_message` returns `parse_mode="HTML"` with escaped plan ID, target window, `LIVE` badge, and completed step count.
