# Proposal — `daily-memory-digest-and-conflict-inbox`

## Why
ב-Phase 21 הוקם `memory_consolidation_service` עם `conflict_resolver.py` שמזהה סתירות בין עובדות (`superseded_by`) וב-Phase 23.5 הוא חובר לשמירה חיה ב-PostgreSQL ו-ChromaDB.
כיום אין למשתמש ממשק יומי או תיבת הכרעה ("Conflict Inbox") שמציגה עובדות סותרות או זיכרונות שהתיישנו ומאפשרת להכריע בלחיצה (`keep_new` / `keep_old` / `forget`) — מה שעלול להשאיר זיכרון לא מעודכן ב-36 הסוכנים.
מטרת השינוי היא להוסיף **Daily Memory Digest & Conflict Inbox**:
1. נקודות קצה ב-`memory_consolidation_service` לשליפת סתירות פתוחות והכרעה מאובטחת (`GET /memory/conflicts`, `POST /memory/conflicts/{conflict_id}/resolve`).
2. פקודת `/memory conflicts` בטלגרם עם כפתורי Inline (`Keep New` / `Keep Old` / `Forget`), פאנל DOM-only ב-`web/control-plane/` (ללא `innerHTML`), וכלי MCP #64 (`memory_conflict_review`).

## What Changes
- **סכמות משותפות, Kafka ו-RBAC (`shared/`):**
  - יצירת `shared/schemas_memory_conflicts.py` (`<= 80 LOC`) עבור `MemoryConflictItem`, `MemoryConflictResolutionRequest`, `MemoryConflictDigest`.
  - הוספת `TOPIC_MEMORY_CONFLICT_RESOLVED = "memory.conflict.resolved"` ל-`shared/events_topics.py`.
  - רישום `memory_conflict_review` ב-`shared/rbac_matrix.py` (`operator`/`admin` ל-`list`, `admin` בלבד ל-`resolve` עם `forget`).
- **מנוע הכרעת סתירות (`services/memory_consolidation_service/`):**
  - יצירת `services/memory_consolidation_service/conflict_inbox.py` (`<= 150 LOC`) לניהול רשימת הסתירות הפתוחות והכרעה (`keep_new`, `keep_old`, `forget`) עם בידוד `tenant_id`.
  - חיווט הנתיבים ב-`services/memory_consolidation_service/main.py` (`<= 200 LOC`).
- **טלגרם, Control Plane וכלי MCP #64:**
  - הרחבת `services/notification_service/services/memory_commands.py` (`<= 200 LOC`) לתמיכה ב-`/memory conflicts`.
  - יצירת `web/control-plane/memory_conflicts.js` (`<= 140 LOC`, DOM-only ללא `innerHTML`) וחיבורו ב-`web/control-plane/index.html`.
  - יצירת `services/mcp_server_service/tools_memory_conflicts.py` (`<= 95 LOC`) ורישום ב-`tools_registry_phase26.py`.

## Capabilities
### New Capabilities
- `daily-memory-digest-and-conflict-inbox`: תיבת הכרעת סתירות זיכרון (`/memory conflicts` + פאנל Control Plane DOM-only), הכרעות `keep_new`/`keep_old`/`forget` מבודדות לפי `tenant_id`, אירוע Kafka `memory.conflict.resolved`, וכלי MCP #64 (`memory_conflict_review`).

## Non-Goals / Out of Scope
- **אין לגעת ב-`app/`** (המונולית המורשת קפואה לחלוטין).
- אין מחיקה אוטומטית של זיכרונות ללא הכרעה מפורשת מהמשתמש או הרשאת `admin`.
- אין שימוש ב-`innerHTML` או הזרקת HTML לא מסונן ב-`web/control-plane/memory_conflicts.js` (DOM APIs בלבד: `createElement` + `textContent`).

## Impact
- **שירותים מושפעים:** `shared/`, `services/memory_consolidation_service/`, `services/notification_service/`, `services/mcp_server_service/`, `web/control-plane/`.
- **בדיקות:** הוספת `tests/test_memory_conflict_inbox.py` (`<= 180 LOC`).
