# oref-alerts-v4a-policy-readiness-intel Specification

## Purpose

מוסיף את שכבת המוכנות והמודיעין של פיקוד העורף (`oref-alerts-v4a-policy-readiness-intel`, Phase 48A): שלושת כלי ה-`MCP` הפנימיים `#92` (`oref_defense_policy_ops`), `#93` (`oref_shelter_readiness_ops`) ו-`#94` (`oref_incident_intelligence_ops`), סוכן `#52` (`OrefEmergencySuiteAgent`), פקודות טלגרם `/oref policy | kit | intel` ו-`HITL v2`.

## Requirements

### Requirement: MCP #92 oref_defense_policy_ops for defense guidelines and calendar alignment
המערכת SHALL לרשום את כלי `MCP` `#92` (`oref_defense_policy_ops`) התומך בקריאת מדיניות ההתגוננות לפי אזור (`get_policy`, `diff_policy`, `check_calendar_conflicts`) ובהצעת `HITL v2` להעברת פגישה למקוון (`propose_meeting_shift`) עם `untrusted_data` ו-`safety_disclaimer`.

#### Scenario: Viewer inspects current defense policy and policy diff for a district
- **GIVEN** משתמש עם תפקיד `viewer` ומאגר מדיניות התגוננות מקומי או חי
- **WHEN** נקרא `oref_defense_policy_ops(action="get_policy", district="ראשון לציון")` או `action="diff_policy"`
- **THEN** מוחזר `{"ok": true, "read_only": true, "executed_write": false, "activity_level": "full|partial|limited|essential", "guidelines": {"education": ..., "workplace": ..., "gatherings": ...}, "untrusted_data": ..., "safety_disclaimer": ...}`.

#### Scenario: Operator proposes shifting an in-person meeting conflicting with limited policy
- **GIVEN** משתמש `operator` ופגישה פיזית של 25 משתתפים באזור תחת הגבלת התקהלות של 10
- **WHEN** נקרא `oref_defense_policy_ops(action="propose_meeting_shift", district="תל אביב", meeting_id="mtg_101", caller_role="operator")`
- **THEN** מוחזרת הצעת `HITL v2` (`hitl_action_type: "oref_policy_meeting_shift"`, `risk_level: "MEDIUM"`, `executed_write: false`, `message: "pending_hitl"`) עם `dry_run_preview` וטיוטת הודעה בעברית.

#### Scenario: Viewer blocked from write proposal
- **WHEN** משתמש `viewer` קורא ל-`propose_meeting_shift`
- **THEN** מוחזר `403` עם `{"ok": false, "error_code": "FORBIDDEN", "executed_write": false}`.

### Requirement: MCP #93 oref_shelter_readiness_ops for emergency kit inventory and accessible shelters
המערכת SHALL לרשום את כלי `MCP` `#93` (`oref_shelter_readiness_ops`) לניהול מלאי תיק חירום וממ"ד מבודד-`tenant` (`kit_summary`, `kit_expiring`, `find_accessible_shelters`) ולהצעת כתיבה דרך `HITL v2` (`propose_kit_update`, `propose_shelter_report`).

#### Scenario: Expiring emergency kit items flagged on 30/14/3 day thresholds
- **GIVEN** פריטי תיק חירום ב-SQLite מבודד-`tenant` עם תאריכי תפוגה בטווח 3, 14 ו-30 יום
- **WHEN** נקרא `oref_shelter_readiness_ops(action="kit_expiring", tenant_id="t1")`
- **THEN** מוחזר `{"ok": true, "read_only": true, "expiring": {"urgent_3d": [...], "soon_14d": [...], "upcoming_30d": [...]}, "readiness_score": ..., "safety_disclaimer": ...}` ללא דליפת נתוני `tenant` אחר.

#### Scenario: Accessible shelter search filters by wheelchair accessibility and capacity
- **WHEN** נקרא `oref_shelter_readiness_ops(action="find_accessible_shelters", city="ראשון לציון", accessible_only=true, min_capacity=50)`
- **THEN** מוחזרים רק מקלטים עם `accessible: true` ו-`capacity >= 50`, כולל `shelter_type`, `deepest_floor`, קישורי ניווט `HTTPS` מאומתים ו-`untrusted_data`.

#### Scenario: Kit mutation and shelter status report require HITL v2
- **WHEN** משתמש `operator` קורא ל-`propose_kit_update` או `propose_shelter_report`
- **THEN** מוחזרת הצעת `HITL v2` (`oref_kit_mutate` או `oref_shelter_report`, `risk_level: "MEDIUM"`, `allow_auto_approve: false`, `executed_write: false`) עם `dry_run_preview`.

### Requirement: MCP #94 oref_incident_intelligence_ops for barrage detection and safe windows
המערכת SHALL לרשום את כלי `MCP` `#94` (`oref_incident_intelligence_ops`) ככלי קריאה בלבד מעל `storage_ro` (`SELECT` + `LIMIT <= 500` + `timeout = 5s`) לזיהוי מטחים (`barrage_clusters`), חישוב משך עד `all_clear` (`recovery_stats`), המלצת חלונות שקט (`safe_windows`) וסיכום שבועי (`weekly_digest`).

#### Scenario: Barrage detection groups simultaneous alerts within configurable window
- **GIVEN** היסטוריית התרעות אמת (ללא `is_drill=true`) ב-`storage_ro`
- **WHEN** נקרא `oref_incident_intelligence_ops(action="barrage_clusters", days=7, cluster_window_seconds=180)`
- **THEN** מוחזר `{"ok": true, "read_only": true, "clusters": [...], "avg_alerts_per_barrage": ..., "untrusted_data": ..., "safety_disclaimer": ...}` עם החרגת תרגילים כברירת מחדל.

#### Scenario: Out-of-bounds query window rejected deterministically
- **WHEN** נשלח `days > 90` או `limit > 500`
- **THEN** מוחזר `400` עם `{"ok": false, "error_code": "OREF_V4_WINDOW_EXCEEDED", "safety_disclaimer": ...}`.

### Requirement: Agent #52 OrefEmergencySuiteAgent and Telegram /oref policy, kit, intel commands
המערכת SHALL להוסיף את סוכן `#52` (`OrefEmergencySuiteAgent`, דומיין `oref_emergency_suite`) ולהרחיב את פקודת `/oref` בתתי-פקודות `policy`, `kit` ו-`intel` עם כרטיסי HTML מוגני `XSS` ואימות `chat.id`.

#### Scenario: Bilingual routing invokes Agent #52 and Telegram returns XSS-safe cards
- **WHEN** מתקבלת שאילתה בעברית או אנגלית על מדיניות התגוננות, מלאי ממ"ד או חלונות שקט, או פקודת `/oref policy ראשון לציון`
- **THEN** הנתב מפנה לדומיין `oref_emergency_suite`, והטלגרם מחזיר כרטיס HTML תקין ללא `XSS`, עם מיסוך `PII` ו-`safety_disclaimer`.

### Requirement: Phase 48A tool registry integrity, 200-LOC ceiling, and zero legacy app edits
המערכת SHALL לעדכן את `TOOL_REGISTRY` מ-`91` ל-`94` כלים, את ספירת הסוכנים מ-`51` ל-`52`, לאכוף תקרת `200` שורות לכל קובץ Python חדש/מעודכן, להשאיר את `app/` ללא שינוי, ולעבור את כל שערי `pytest`, `ruff`, `evals` ו-`docker compose config -q`.

#### Scenario: Full Phase 48A CI verification gates pass
- **WHEN** מופעלים `scripts/check_line_limits.py`, `ruff check .`, `pytest tests/ -q`, `evals.runner --mode deterministic --strict` ו-`docker compose config -q`
- **THEN** כל הבדיקות עוברות בקוד יציאה `0`, ספירת הכלים היא `94`, `evals/oref_alerts_v4a.py` עובר בציון `1.0`, ו-`git diff --name-only app/` ריק.
