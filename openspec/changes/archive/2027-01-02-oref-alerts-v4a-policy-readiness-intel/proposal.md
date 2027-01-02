# Proposal — Phase 48A (`oref-alerts-v4a-policy-readiness-intel`)

## Why

כלי `MCP` `#90` (`oref_alerts_ops`) כבר מכסה התרעות חיות, היסטוריה, מפות, מקלטים בסיסיים וצ'ק-אין (Phases 44–47), אך אינו מספק כלים ייעודיים למוכנות אזרחית שוטפת ומודיעין היסטורי. **Phase 48A** הוא החלק הראשון מתוך פיצול `oref-alerts-v4` לשני PRs ממוקדים: הוא מוסיף **3 כלי MCP פנימיים (`#92`–`#94`)** וסוכן ייעודי (`#52`) המתמקדים במדיניות ההתגוננות, ניהול מלאי ותפוגות של תיק החירום/ממ"ד, ומודיעין מטחים וחלונות שקט — בעוד ש-**Phase 48B** יטפל בהסלמה משפחתית, רציפות DevOps ופדרציית MCP חיצונית.

## What Changes

- **MCP `#92` — `oref_defense_policy_ops` (מדיניות התגוננות, לימודים ועבודה):** קריאת מדיניות לפי אזור הנחיות (`full`/`partial`/`limited`/`essential`), זיהוי שינויים (`diff_policy`), הצלבה מול פגישות פיזיות ביומן (`check_calendar_conflicts`), והצעת `HITL v2` (`oref_policy_meeting_shift`, `MEDIUM`) למעבר לפגישה מקוונת.
- **MCP `#93` — `oref_shelter_readiness_ops` (מלאי תיק חירום, תפוגות ונגישות מקלטים):** ניהול מלאי ממ"ד ב-SQLite מבודד-`tenant` עם התראות תפוגה `30/14/3` ימים (`kit_summary`, `kit_expiring`), סינון מקלטים ציבוריים לפי נגישות וקיבולת (`find_accessible_shelters`), ודיווחי מצב מקלטים/עדכון מלאי דרך `HITL v2` (`oref_kit_mutate`, `oref_shelter_report`, `MEDIUM`).
- **MCP `#94` — `oref_incident_intelligence_ops` (מודיעין מטחים וחלונות שקט):** כלי קריאה בלבד מעל `storage_ro` (`SELECT` + `LIMIT <= 500` + `timeout = 5s`) לזיהוי מטחים מקבילים (`barrage_clusters`), חישוב זמן ממוצע עד `all_clear` (`recovery_stats`), המלצת חלונות שקט (`safe_windows`), ודוח סיכום שבועי (`weekly_digest`).
- **סוכן `#52` (`OrefEmergencySuiteAgent`) ופקודות טלגרם:** דומיין `oref_emergency_suite` דו-לשוני ותתי-פקודות `/oref policy | kit | intel` עם כרטיסי HTML מוגני `XSS`.

## Capabilities

### New Capabilities
- `oref-alerts-v4a-policy-readiness-intel`: מוסיף את כלי `MCP` `#92`, `#93` ו-`#94`, את סוכן `#52` (`OrefEmergencySuiteAgent`), את תתי-פקודות הטלגרם `/oref policy | kit | intel`, מדיניות `HITL v2` ו-Evals דטרמיניסטיים.

### Modified Capabilities
<!-- אין שינוי שובר בדרישות קיימות; כלי #90 וכל יכולות Phases 44–47 נשארות תואמות לאחור במלואן. -->

## Non-Goals / Out of Scope

- **אין שינוי במונולית המורשה `app/`**: כל הקוד החדש נכתב אך ורק תחת `services/`, `shared/`, `evals/` ו-`tests/`.
- **מחוץ להיקף Phase 48A (נדחה ל-Phase 48B):** כלי `#95` (`oref_family_comm_ops`), כלי `#96` (`oref_continuity_ops`), ותבניות פדרציית `mcp_meta_broker` (`#87`).
- **אין החלפה למערכת ההתרעה הרשמית:** כל פלט כולל `safety_disclaimer` וקישור ל-`https://www.oref.org.il`.
- **אין פעולת כתיבה ללא `HITL v2`:** כל מוטציה (`oref_policy_meeting_shift`, `oref_kit_mutate`, `oref_shelter_report`) עוברת דרך `allow_auto_approve: false` ו-`dry_run_preview`.
- **אין חריגה מ-`200 LOC` ואין תלויות חדשות:** כל מודול Python חדש עומד ב-`scripts/check_line_limits.py` וללא שינויים ב-`requirements.txt`.

## Impact

- **ספירת כלים וסוכנים:** `TOOL_REGISTRY` עולה מ-**`91 -> 94`**, ספירת הסוכנים עולה מ-**`51 -> 52`**.
- **שירותים מושפעים:** `shared/`, `services/mcp_server_service/`, `services/hitl_service/`, `services/ops_agent_service/`, `services/notification_service/`.
- **בדיקות ו-Evals:** `tests/test_phase48a_oref_mcp_suite.py`, עדכון assertions (`91 -> 94`, `51 -> 52`), ו-`evals/oref_alerts_v4a.py`.
