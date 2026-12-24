# Proposal — `calcom-smart-scheduling-bridge`

## Why
תיאום פגישות מול לקוחות, מראיינים או שותפים דורש בדיקת זמינות והחלפת הודעות חוזרת. שרת ה-MCP הרשמי של **Cal.com** (`mcp.cal.com`) מאפשר בדיקת חלונות פנויים וניהול פגישות בצורה מובנית.
מטרת השינוי היא לשלב את **Cal.com MCP** (`calcom_scheduling_bridge`, **MCP #68**) עם הפרדת אבטחה קשיחה: בדיקת חלונות פנויים (`action="slots"`) היא Read-Only, בעוד כל פעולת קביעה או דחייה (`action="book"` / `"reschedule"`) מחייבת **אישור HITL מפורש** (`hitl_required=True`, `booked=False`, `allow_auto_approve: false`).

## What Changes
- **סכמות משותפות, Kafka ו-RBAC (`shared/`):**
  - הוספת `CalcomSlotsRequest`, `CalcomSlot`, `CalcomBookingDraftRequest`, `CalcomBookingDraftResponse` ב-`shared/schemas_phase28.py` (`<= 120 LOC`).
  - הוספת `TOPIC_MCP_CALCOM_BOOKING_REQUESTED = "mcp.calcom.booking.requested"` ל-`shared/events_topics.py`.
  - רישום `calcom_scheduling_bridge` ב-`shared/rbac_matrix.py` (`operator`/`developer`/`admin`).
- **מחבר Cal.com MCP + שער HITL + MCP #68 + טלגרם:**
  - הוספת מחבר ל-`MCP_CALCOM_URL` (ברירת מחדל `https://mcp.cal.com`, עם `OFFLINE_FALLBACK=true`) ב-`services/ops_agent_service/mcp_connectors_phase28.py`.
  - הוספת מדיניות HITL `calcom_book_meeting` ב-`services/hitl_service/policies.yaml` (`risk: HIGH`, `allow_auto_approve: false`, `ttl_seconds: 900`).
  - יצירת `services/mcp_server_service/tools_calcom.py` (`<= 115 LOC`) ורישום כלי MCP `#68` ב-`tools_registry_phase28.py` (סה"כ **68 כלי MCP**).
  - חיווט פקודות `/cal slots` ו-`/cal book` ב-`services/notification_service/services/phase28_commands.py`.

## Capabilities
### New Capabilities
- `calcom-smart-scheduling-bridge`: בדיקת זמינות Read-Only (`slots`) וטיוטות קביעה/דחייה של פגישות בשער HITL קשיח (`book`/`reschedule`) מול Cal.com MCP (`calcom_scheduling_bridge`, MCP #68), פקודות `/cal`, ואירוע `mcp.calcom.booking.requested`.

## Non-Goals / Out of Scope
- **אין לגעת ב-`app/`** (המונולית המורשת קפואה לחלוטין).
- אין קביעה, ביטול או שליחת זימון חיצוני אוטומטי ללא אישור HITL מפורש מהמשתמש.
- אין שמירת כתובות אימייל או טלפונים גולמיים של משתתפים ב-Kafka.

## Impact
- **שירותים מושפעים:** `shared/`, `services/ops_agent_service/`, `services/mcp_server_service/`, `services/hitl_service/`, `services/notification_service/`.
- **בדיקות:** `tests/test_phase28_external_mcp_trio.py` + עדכון ספירת `TOOL_REGISTRY` (`65 -> 68`) + תרחישי Eval דטרמיניסטיים.
