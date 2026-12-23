# Proposal — `local-dev-env-doctor-and-autofix`

## Why
`pc_health_watchdog` בודק כיום רק מדדי חומרה (CPU/RAM/Disk) וזמינות בסיסית של `local_pc_bridge`, אך התקלות השכיחות בפיתוח היומיומי של `devworkspace-ops-crew` על Windows הן:
1. פורטים קריטיים תפוסים (`8000`, `8001`, `8080`, `8091`, `8787`) או שירותים לא זמינים.
2. חוסר סנכרון בין `.env.example` ל-`.env` (מפתחות נדרשים חסרים).
3. חריגה מתקרת 200 שורות או `openspec` לא תקין לפני Commit/PR.
מטרת השינוי היא להוסיף **Local Dev Env Doctor** בפקודת `/doctor [all|ports|env|bridge]` ובכלי MCP #63 (`dev_env_doctor`), שמפיק דוח אבחון Read-Only מאובטח (שמות מפתחות בלבד, **לעולם לא ערכי סודות**) ומציע פעולת תיקון `HITL`-gated במקרה של תקלה.

## What Changes
- **סכמות משותפות, Kafka ו-RBAC (`shared/`):**
  - יצירת `shared/schemas_dev_doctor.py` (`<= 80 LOC`) עבור `DoctorCheckItem`, `DoctorReport`, `DoctorRemediationSuggestion`.
  - הוספת `TOPIC_DEV_DOCTOR_REPORTED = "dev.doctor.reported"` ל-`shared/events_topics.py`.
  - רישום `dev_env_doctor` ב-`shared/rbac_matrix.py` (`developer`/`operator`/`admin` לאבחון Read-Only).
- **מנוע אבחון (`services/local_pc_bridge/` + `services/mcp_server_service/`):**
  - יצירת `services/local_pc_bridge/dev_doctor_router.py` (`<= 145 LOC`) החושף `GET /pc/doctor/report` (מוגן HMAC, בודק פורטים מתוך רשימת שירותי DevWorkspace בלבד, זמינות Bridge, והשוואת מפתחות `.env.example` מול `.env` ללא קריאה או החזרה של ערכי סודות).
  - חיווט ב-`services/local_pc_bridge/main.py` (`<= 200 LOC`).
  - יצירת `services/mcp_server_service/tools_dev_doctor.py` (`<= 100 LOC`) ורישום ב-`tools_registry_phase26.py`.
- **טלגרם (`services/notification_service/`):**
  - יצירת `services/notification_service/services/doctor_commands.py` (`<= 115 LOC`) לפקודת `/doctor [all|ports|env|bridge]`.

## Capabilities
### New Capabilities
- `local-dev-env-doctor-and-autofix`: אבחון סביבת פיתוח מקומית (`/doctor`), בדיקת פורטים של שירותי המערכת, זמינות Bridge, ו-Diff של שמות מפתחות `.env.example` מול `.env` ללא חשיפת ערכים, אירוע Kafka `dev.doctor.reported`, וכלי MCP #63 (`dev_env_doctor`).

## Non-Goals / Out of Scope
- **אין לגעת ב-`app/`** (המונולית המורשת קפואה לחלוטין).
- **אפס חשיפת סודות:** הדוקטור בודק אך ורק שמות מפתחות (`KEY_NAME`) והאם הוגדר ערך לא-ריק (`is_set: bool`), ולעולם אינו מחזיר או מתעד את ערכי `.env`.
- אין הרצת תיקונים אוטומטית (כגון restart או הריגת תהליך על פורט) ללא אישור HITL מפורש.

## Impact
- **שירותים מושפעים:** `shared/`, `services/local_pc_bridge/`, `services/notification_service/`, `services/mcp_server_service/`.
- **בדיקות:** הוספת `tests/test_local_dev_env_doctor.py` (`<= 180 LOC`).
