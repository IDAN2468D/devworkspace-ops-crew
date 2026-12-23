# Proposal — `smart-file-drop-relay`

## Why
ב-PR #77 נוסף `smart-clipboard-relay` שמעביר טקסטים וקישורים עד `8192` תווים בין טלגרם ל-Windows PC.
הצעד הבא הטבעי הוא העברת **קבצים, מסמכי PDF ותמונות** בבטחה בין הנייד/טלגרם למחשב המקומי:
1. שליחת קובץ/PDF/תמונה מטלגרם (`/drop` או העלאת מסמך) -> אימות סיומת, גודל (`<= 15 MB`) ו-path traversal guard -> שמירה אוטומטית בתיקיית drop מורשית ב-Windows (`Downloads\DevWorkspace-Drop`) דרך `local_pc_bridge`.
2. אופציית אינדוקס אוטומטי (`--index`) שמעבירה את הקובץ ל-`document_ingestion_service` כדי שניתן יהיה לשאול עליו שאלות RAG מיד.
3. משיכת קובץ אחרון מתיקיית ה-Drop במחשב לטלגרם (`/drop pull <filename>`) מוגנת ב-`admin` RBAC + HITL approval, וכלי MCP #57 (`file_drop_relay`).

## What Changes
- **סכמות משותפות, Kafka ו-RBAC (`shared/`):**
  - יצירת `shared/schemas_file_relay.py` (`<= 90 LOC`) עם `FileDropRequest`, `FileDropResult`, `AllowedExtension`.
  - הוספת `TOPIC_FILE_RELAYED = "file.relayed"` ל-`shared/events_topics.py`.
  - רישום `file_drop_relay` ב-`shared/rbac_matrix.py` (`admin`-only + HITL למשיכת קבצים).
- **נקודות קצה ב-`local_pc_bridge` (`services/local_pc_bridge/`):**
  - יצירת `file_relay_executors.py` (`<= 155 LOC`) עם allowlist סיומות (`.pdf`, `.png`, `.jpg`, `.jpeg`, `.txt`, `.md`, `.csv`, `.json`), מגבלת גודל `15 MB`, חסימת `..` / symlink traversal, וחישוב SHA-256.
  - יצירת `file_relay_router.py` (`<= 65 LOC`) וחיווט ב-`main.py` (שמירה על `<= 200 LOC`).
- **פקודת טלגרם (`/drop`) וכלי MCP #57:**
  - יצירת `services/notification_service/services/file_relay_commands.py` (`<= 155 LOC`) וחיווט ב-`command_router.py`.
  - יצירת `services/mcp_server_service/tools_file_relay.py` (`<= 105 LOC`) ורישום ב-`tools_registry_phase25.py`.

## Capabilities
### New Capabilities
- `smart-file-drop-relay`: העברה דו-כיוונית מאובטחת של קבצים/PDF/תמונות בין טלגרם ל-Windows PC עם allowlist סיומות, path-traversal guard, אינדוקס אופציונלי ב-`document_ingestion_service`, אירוע `file.relayed`, וכלי MCP #57 (`file_drop_relay`).

## Non-Goals / Out of Scope
- **אין לגעת ב-`app/`** (המונולית המורשת קפואה לחלוטין).
- אין הרצת קבצים בינאריים או סקריפטים (`.exe`, `.ps1`, `.bat`, `.sh`, `.dll` חסומים לחלוטין).
- אין גישה חופשית למערכת הקבצים מחוץ לתיקיית `DEVWORKSPACE_DROP_DIR` המוגדרת ב-allowlist.

## Impact
- **שירותים מושפעים:** `shared/`, `services/local_pc_bridge/`, `services/notification_service/`, `services/mcp_server_service/`, `services/document_ingestion_service/`.
- **בדיקות:** הוספת `tests/test_smart_file_drop_relay.py` (`<= 185 LOC`).
