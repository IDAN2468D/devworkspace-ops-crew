# Spec Delta

## Purpose

מרחיב את חבילת פיקוד העורף (**Phase 49**, `oref-alerts-v5-colors-drill-route`) עם מכונת מצבים מדורגת `Yellow / Red / Green` (בהתאם לעדכון האפליקציה הרשמי), כלי `MCP` `#97` (`oref_drill_chaos_ops`) לתרגול יבש ומדידת `SLA`, וכלי `MCP` `#98` (`oref_route_shield_ops`) למגן מסלול נהיגה ומציאת מחסה קדימה — תוך שמירה על `HITL v2`, הגנת `XSS`, תקרת `200 LOC` ואפס שינויים ב-`app/`.

## ADDED Requirements

### Requirement: Yellow Red Green chronological state machine with stale-event guard
המערכת SHALL לממש מכונת מצבים דטרמיניסטית (`idle`, `yellow`, `red`, `green`) ב-`shared/oref_state_machine.py` עם מיפוי צבע, `sound_profile` ייעודי ופיד כרונולוגי אחוד. אירוע `green` או `yellow` ישן לא ידרוס מצב `red` פעיל, וכל `event_id` יעובד פעם אחת בלבד (`idempotent`).

#### Scenario: Standard Yellow to Red to Green transition emits distinct sound profiles
- **GIVEN** אזור נמצא במצב `idle`
- **WHEN** מתקבלים ברצף אירועים עם `event_id` חדשים: `early_warning` (`t=1`), `rocket_alert` (`t=2`), ו-`all_clear` (`t=3`)
- **THEN** המצב עובר `idle -> yellow -> red -> green`, מופקים הפרופילים `oref_early_yellow`, `oref_siren_red`, `oref_all_clear_green`, ושלושתם נשמרים בפיד הכרונולוגי בסדר עולה.

#### Scenario: Stale green event cannot clear an active red alert
- **GIVEN** אזור נמצא במצב `red` עם `event_ts=200`
- **WHEN** מתקבל אירוע `all_clear` ישן יותר עם `event_ts=150`
- **THEN** המצב נשאר `red`, הפעולה נרשמת כ-`ignored_stale: true`, ולא נשלחת הודעת הרגעה שגויה.

### Requirement: MCP #97 oref_drill_chaos_ops for dry-run drills and end-to-end SLA reporting
המערכת SHALL לרשום את כלי `MCP` `#97` (`oref_drill_chaos_ops`) התומך ב-`list_scenarios`, `run_dry_drill`, `get_drill_report` ו-`propose_live_drill`. כל ריצת Dry-Run תסומן חובה ב-`is_drill: true` ובבאנר `DRILL / SIMULATION`, תמדוד `latency_ms` לכל ערוץ ותפיק דוח `SLA`. כל תרגיל Live ידרוש `HITL v2` (`HIGH`, `allow_auto_approve: false`).

#### Scenario: Dry-run chaos drill measures channel SLA without triggering real alerts
- **WHEN** נקרא `oref_drill_chaos_ops(action="run_dry_drill", scenario="api_outage_fallback", sla_ms=1500, tenant_id="t1")`
- **THEN** מוחזר דוח הכולל `is_drill: true`, `drill_banner`, מדדי `overlay_ms`/`telegram_ms`/`home_assistant_ms`/`voice_pwa_ms`, `sla_passed: true|false`, ו-`executed_live_alert: false`.

#### Scenario: Live drill proposal enforces HITL v2 HIGH gate
- **WHEN** משתמש `operator` קורא ל-`oref_drill_chaos_ops(action="propose_live_drill", scenario="standard_y_r_g")`
- **THEN** מוחזרת הצעת `HITL v2` (`oref_live_drill`, `risk_level: "HIGH"`, `allow_auto_approve: false`, `executed_write: false`) ללא שידור אוטומטי.

### Requirement: MCP #98 oref_route_shield_ops for forward-on-route shelters and driving cues
המערכת SHALL לרשום את כלי `MCP` `#98` (`oref_route_shield_ops`) התומך ב-`evaluate_route_shields`, `detect_dead_zones` ו-`voice_driving_cue`. הכלי יחזיר רק מקלטים הנמצאים **קדימה** ביחס לכיוון התנועה (`heading`), יסמן מקטעים ללא מחסה (`dead_zone`), ויספק הנחיה קולית קצרה (`<= 12` מילים) עם `offline_cached` fallback.

#### Scenario: Forward heading filter excludes shelters located behind the vehicle
- **GIVEN** נהג נוסע צפונה (`heading_deg=0`) וקיימים שני מקלטים: אחד מדרום לרכב ואחד 400 מטר מצפון לאורך המסלול
- **WHEN** נקרא `oref_route_shield_ops(action="evaluate_route_shields", heading_deg=0, waypoints=[...])`
- **THEN** מוחזר רק המקלט הצפוני עם `direction: "ahead"`, `distance_m: 400` ו-`excluded_behind_count: 1`.

#### Scenario: Highway dead-zone detection and hands-free voice cue degrade safely offline
- **WHEN** נקרא `detect_dead_zones` ללא חיבור לספק ניווט חי
- **THEN** מוחזר `{"ok": true, "mode": "offline_cached", "dead_zones": [...], "voice_cue_he": ..., "safety_disclaimer": ...}` כשהאורך של `voice_cue_he` הוא עד `12` מילים.

### Requirement: Telegram /oref state, drill, route subcommands and Agent #52 extension
המערכת SHALL להרחיב את סוכן `#52` (`OrefEmergencySuiteAgent`) ואת פקודת `/oref` בתתי-פקודות `state`, `drill` ו-`route` עם כרטיסי HTML מוגני `XSS`, אימות `chat.id`, תגית צבע (`🟡`/`🔴`/`🟢`) ובאנר `DRILL / SIMULATION` בכל פלט תרגיל.

#### Scenario: Telegram /oref drill renders XSS-safe HTML with explicit simulation banner
- **WHEN** משתמש שולח `/oref drill standard_y_r_g`
- **THEN** מוחזר כרטיס HTML מוגן `XSS` הכולל באנר `DRILL / SIMULATION`, תוצאות `latency_ms` לכל ערוץ ו-`safety_disclaimer`.

### Requirement: Phase 49 registry integrity, 200-LOC ceiling, and zero legacy app edits
המערכת SHALL לעדכן את `TOOL_REGISTRY` מ-`96` ל-`98` כלים, לאכוף תקרת `200` שורות לכל קובץ Python חדש או מעודכן, להשאיר את `app/` ללא שינוי, ולעבור את כל שערי `pytest`, `ruff`, `evals` ו-`docker compose config -q`.

#### Scenario: Full Phase 49 CI verification gates pass
- **WHEN** מופעלים `scripts/check_line_limits.py`, `ruff check .`, `pytest tests/ -q`, `evals.runner --mode deterministic --strict` ו-`docker compose config -q`
- **THEN** כל הבדיקות עוברות בקוד יציאה `0`, ספירת הכלים היא `98`, `evals/oref_alerts_v5.py` עובר בציון `1.0`, ו-`git diff --name-only app/` ריק.
