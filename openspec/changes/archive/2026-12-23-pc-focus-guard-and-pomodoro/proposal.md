# Proposal — `pc-focus-guard-and-pomodoro`

## Why
`local_pc_bridge` יודע כיום לפתוח אפליקציות ולנטר משאבי מערכת (`pc_health_watchdog`), ו-`notification_service` מנהל איגוד התראות ב-`debouncer.py`, אבל אין עדיין **מצב פוקוס עמוק (Deep Work / Pomodoro)** שמרכז אותם יחד.
במהלך עבודה מרוכזת או לימודים, התראות טלגרם לא-קריטיות ואפליקציות מסיחות (כמו דפדפני מדיה/צ'אט) שוברות רצף.
מטרת השינוי היא להוסיף **PC Focus Guard** מבוקר:
1. הפעלה/סטטוס/עצירה של סשן פוקוס (`25`/`50`/`90` דקות) דרך `/focus start|status|stop` בטלגרם או כלי MCP #61 (`pc_focus_session`).
2. השתקת התראות לא-קריטיות (`LOW`/`MEDIUM`) למשך הסשן תוך שמירת מעבר חופשי להתראות `CRITICAL` (כמו SRE/Watchdog).
3. סגירה מבוקרת של אפליקציות מסיחות **מתוך Allowlist מוגדר בלבד** (ברירת מחדל `dry_run=True`, וביצוע בפועל רק באישור HITL / `admin`).

## What Changes
- **סכמות משותפות, Kafka ו-RBAC (`shared/`):**
  - יצירת `shared/schemas_pc_focus.py` (`<= 80 LOC`) עבור `FocusSessionRequest`, `FocusSessionState`, `FocusSummary`.
  - הוספת `TOPIC_PC_FOCUS_SESSION = "pc.focus.session"` ל-`shared/events_topics.py`.
  - רישום `pc_focus_session` ב-`shared/rbac_matrix.py` (`operator`/`admin` ל-`status`, `admin` ל-`start`/`stop`).
- **גשר PC מקומי (`services/local_pc_bridge/`):**
  - יצירת `services/local_pc_bridge/focus_guard_router.py` (`<= 140 LOC`) עם `POST /pc/focus/start`, `GET /pc/focus/status`, `POST /pc/focus/stop` (מוגני HMAC, Allowlist בלבד לסגירת אפליקציות מסיחות, ללא סגירת תהליכי מערכת).
  - חיווט ב-`services/local_pc_bridge/main.py` (`<= 200 LOC`).
- **טלגרם + כלי MCP #61 (`services/notification_service/`, `services/mcp_server_service/`):**
  - יצירת `services/notification_service/services/focus_commands.py` (`<= 135 LOC`) לפקודת `/focus` והשתקת התראות לא-קריטיות בזמן סשן פעיל.
  - יצירת `services/mcp_server_service/tools_pc_focus.py` (`<= 95 LOC`) ורישום ב-`tools_registry_phase26.py`.

## Capabilities
### New Capabilities
- `pc-focus-guard-and-pomodoro`: ניהול סשן פוקוס עמוק (`/focus start|status|stop`), השתקת התראות לא-קריטיות (עם עקיפת `CRITICAL`), סגירת אפליקציות מסיחות מ-Allowlist בלבד, אירוע Kafka `pc.focus.session`, וכלי MCP #61 (`pc_focus_session`).

## Non-Goals / Out of Scope
- **אין לגעת ב-`app/`** (המונולית המורשת קפואה לחלוטין).
- אין הריגת תהליכים אקראיים או תהליכי מערכת של Windows — רק שמות תהליכים המופיעים ב-`FOCUS_DISTRACTION_ALLOWLIST`.
- אין חסימת התראות `CRITICAL` (SRE, אבטחה, או Watchdog) גם בזמן סשן פוקוס פעיל.

## Impact
- **שירותים מושפעים:** `shared/`, `services/local_pc_bridge/`, `services/notification_service/`, `services/mcp_server_service/`.
- **בדיקות:** הוספת `tests/test_pc_focus_guard.py` (`<= 180 LOC`).
