# Proposal — `pc-health-watchdog-alerts`

## Why
בקומיט האחרון (`4fb8f70`) ייצבת את סריקת התהליכים של `psutil` ב-`local_pc_bridge/executors.py` עם מגבלת סריקה בטוחה.
כיום המערכת לא מתריעה באופן יזום כשהמחשב הביתי עמוס (CPU / RAM / Disk מעל סף), כש-`local_pc_bridge` מתנתק (למשל בכניסה למצב שינה של Windows) או כשחוזר אונליין.
מטרת השינוי היא להוסיף **PC & Bridge Health Watchdog** פרואקטיבי:
1. איסוף מדדי מערכת קלי משקל (`cpu_percent`, `ram_percent`, `disk_percent`, `top_processes` מוגבל) דרך `local_pc_bridge` עם cooldown נגד הצפת התראות.
2. משימת Watchdog מחזורית ב-`scheduler_service` שמזהה חריגות סף או מעבר מצב (`online -> offline` / `offline -> online`) ושולחת התראה ממוקדת בטלגרם עם כפתור **HITL** אופציונלי (למשל סגירת תהליך חריג או בדיקת סטטוס).
3. חשיפת פקודת `/pchealth` בטלגרם וכלי MCP #59 (`pc_health_watchdog`).

## What Changes
- **סכמות משותפות, Kafka ו-RBAC (`shared/`):**
  - יצירת `shared/schemas_pc_watchdog.py` (`<= 85 LOC`) עבור `PCHealthSnapshot`, `WatchdogThresholds`, `WatchdogAlert`.
  - הוספת `TOPIC_PC_HEALTH_ALERT = "pc.health.alert"` ל-`shared/events_topics.py`.
  - רישום `pc_health_watchdog` ב-`shared/rbac_matrix.py` (`operator`/`admin` לסטטוס, `admin` לשינוי ספים).
- **נקודת קצה ב-`local_pc_bridge` (`services/local_pc_bridge/`):**
  - יצירת `health_watchdog_router.py` (`<= 75 LOC`) החושף `GET /pc/health/metrics` (HMAC, סריקת `psutil` מוגבלת ל-top 5 תהליכים ללא ארגומנטים רגישים).
  - חיווט ב-`services/local_pc_bridge/main.py` (`<= 200 LOC`).
- **Watchdog ב-`scheduler_service` + כלי MCP #59:**
  - יצירת `services/scheduler_service/pc_health_watchdog.py` (`<= 155 LOC`) עם זיהוי חריגות, מעקב state transitions (`online`/`offline`), ו-cooldown של 15 דקות לכל סוג התראה.
  - יצירת `services/mcp_server_service/tools_pc_watchdog.py` (`<= 100 LOC`) ורישום ב-`tools_registry_phase25.py`.
  - חיווט `/pchealth` ב-`services/notification_service/services/command_router.py` (או מודול ייעודי אם נדרש לשמירת `<= 200 LOC`).

## Capabilities
### New Capabilities
- `pc-health-watchdog-alerts`: ניטור פרואקטיבי של CPU/RAM/Disk ומצב `local_pc_bridge` (sleep/wake), התראות טלגרם עם cooldown למניעת spam, אירוע Kafka `pc.health.alert`, פקודת `/pchealth`, וכלי MCP #59 (`pc_health_watchdog`).

## Non-Goals / Out of Scope
- **אין לגעת ב-`app/`** (המונולית המורשת קפואה לחלוטין).
- אין הריגת תהליכים אוטומטית (Auto-Kill) ללא אישור HITL מפורש מהמשתמש.
- אין איסוף `cmdline` מלא של תהליכים כדי למנוע דליפת סודות או משתני סביבה.

## Impact
- **שירותים מושפעים:** `shared/`, `services/local_pc_bridge/`, `services/scheduler_service/`, `services/mcp_server_service/`, `services/notification_service/`.
- **בדיקות:** הוספת `tests/test_pc_health_watchdog.py` (`<= 180 LOC`).
