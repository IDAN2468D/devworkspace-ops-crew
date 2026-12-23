# Proposal — `smart-clipboard-relay`

## Why
כיום העברת טקסט, קישורים או קטעי קוד בין המחשב המקומי (Windows), סמארטפון **Android** וטלגרם דורשת שליחה ידנית או פתיחת קבצים.
מטרת השינוי היא להוסיף מנוע **Smart Clipboard & Context Handoff** (`/clip get | set <text> | send <target>`) שמאפשר לסוכן ולמשתמש להעביר תוכן בבטחה בין המכשירים:
1. שמירה/קריאה מבוקרת של ה-Clipboard בזיכרון עם **TTL קצר** (ברירת מחדל 10 דקות) ו-**Zero-Trust PII/Secret Redaction** שחוסם סיסמאות, מפתחות API וטוקנים לפני שליחה.
2. גשר מאובטח ב-`local_pc_bridge` (`127.0.0.1:8787`, HMAC) לקריאת/כתיבת ה-Clipboard של Windows עם מצב `dry_run` ו-Offline Fallback.
3. חשיפת כלי MCP #53 (`clipboard_relay`) כך שסוכני המערכת יוכלו להעביר הקשר בין מכשירים לבקשת המשתמש (כמו *"שלח את הקישור מהמחשב לטלפון"*).

## What Changes
- **סכמות משותפות, Kafka ו-RBAC (`shared/`):**
  - יצירת `shared/schemas_clipboard.py` (`<= 85 LOC`) עם `ClipboardAction`, `ClipboardRequest`, `ClipboardPayload`, `ClipboardResult`.
  - הוספת `TOPIC_CLIPBOARD_RELAYED = "clipboard.relayed"` ל-`shared/events_topics.py`.
  - רישום `clipboard_relay` ב-`shared/rbac_matrix.py` (מוגבל ל-`admin` בלבד לכתיבה/שליחה, Read-Only ל-preview).
- **נקודות קצה ב-`local_pc_bridge` (`services/local_pc_bridge/`):**
  - יצירת `clipboard_executors.py` (`<= 140 LOC`) עם `get_clipboard`, `set_clipboard`, מיסוך PII/סודות (`mask_pii_and_secrets`), תקרת אורך (`8192` תווים), וחסימת תוכן חשאי.
  - הוספת `APIRouter` קצר ב-`clipboard_router.py` (`<= 60 LOC`) וחיווט `include_router` ב-`main.py` (שמירה על `<= 200 LOC`).
- **פקודת טלגרם (`/clip`, `services/notification_service/services/`):**
  - יצירת `clipboard_commands.py` (`<= 165 LOC`) המממש `/clip get`, `/clip set <text>`, `/clip send phone|pc <text>` עם `admin` RBAC, TTL בזיכרון ופרסום `clipboard.relayed`.
  - חיווט `/clip` ב-`command_router.py` (תוך שמירה על `<= 200 LOC`).
- **כלי MCP #53 (`services/mcp_server_service/`):**
  - יצירת `tools_clipboard.py` (`<= 110 LOC`) ורישום ב-`tools_registry_phase24.py`.

## Capabilities
### New Capabilities
- `smart-clipboard-relay`: העברה מאובטחת של טקסט/קוד/קישורים בין Windows PC, Android וטלגרם (`/clip get | set | send`) עם חסימת סודות/PII, TTL בזיכרון, אירוע Kafka `clipboard.relayed`, וכלי MCP #53 (`clipboard_relay`).

## Non-Goals / Out of Scope
- **אין לגעת ב-`app/`** (המונולית המורשת קפואה לחלוטין).
- אין שמירת היסטוריית Clipboard בדיסק או ב-DB (זיכרון נדיף עם TTL בלבד).
- אין העברת קבצים בינאריים גדולים בשינוי זה (טקסט/קישורים/קוד עד `8192` תווים בלבד).
- אין חשיפת סודות, טוקנים או סיסמאות — כל דפוס חשאי נחסם או ממוסך אוטומטית.

## Impact
- **שירותים מושפעים:** `shared/`, `services/local_pc_bridge/`, `services/notification_service/`, `services/mcp_server_service/`.
- **בדיקות:** הוספת `tests/test_smart_clipboard_relay.py` (`<= 190 LOC`).
