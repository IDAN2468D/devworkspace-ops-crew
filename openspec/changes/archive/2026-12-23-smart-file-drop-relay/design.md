# Design — `smart-file-drop-relay`

## 1. ארכיטקטורה וזרימת נתונים
```text
Telegram `/drop list | push | pull <file> [--index]`
  -> notification_service (`command_router.py` -> `file_relay_commands.py`)
  -> Admin RBAC + Extension Allowlist + Size Cap (15 MB)
  -> `local_pc_bridge` (`file_relay_router.py` -> `file_relay_executors.py`, HMAC)
       ├─ GET  /pc/files/drop           -> list files in allowlisted drop dir
       ├─ POST /pc/files/drop           -> save validated file (base64/multipart)
       └─ GET  /pc/files/drop/{name}    -> pull file (HITL-gated)
  -> Optional: `document_ingestion_service` (OCR + RAG index)
  -> Publish `TOPIC_FILE_RELAYED` (`file.relayed`, metadata only — NO file bytes in Kafka!)
```

## 2. מיפוי קבצים ותקרת 200 שורות
| קובץ | פעולה | אחריות יחידה | תקרת שורות |
|---|---|---|---|
| `shared/schemas_file_relay.py` | `Create` | מודלי Pydantic v2 ל-File Drop Relay | `<= 90` |
| `shared/events_topics.py` | `Modify` | הוספת `TOPIC_FILE_RELAYED = "file.relayed"` | `<= 145` |
| `shared/rbac_matrix.py` | `Modify` | רישום `file_drop_relay` (Admin-only) | `<= 195` |
| `services/local_pc_bridge/file_relay_executors.py` | `Create` | שמירה/רשימה/משיכה עם allowlist ו-traversal guard | `<= 155` |
| `services/local_pc_bridge/file_relay_router.py` | `Create` | נתיבי `/pc/files/drop` מוגנים ב-HMAC | `<= 65` |
| `services/local_pc_bridge/main.py` | `Modify` | `bridge_app.include_router(file_relay_router)` | `<= 200` |
| `services/notification_service/services/file_relay_commands.py` | `Create` | פקודת `/drop` + אינדוקס RAG אופציונלי + Kafka | `<= 155` |
| `services/notification_service/services/command_router.py` | `Modify` | חיווט `/drop` (שמירה על `<= 200 LOC`) | `<= 200` |
| `services/mcp_server_service/tools_file_relay.py` | `Create` | כלי MCP #57 `file_drop_relay` | `<= 105` |
| `services/mcp_server_service/tools_registry_phase25.py` | `Modify` | רישום `file_drop_relay` | `<= 110` |
| `tests/test_smart_file_drop_relay.py` | `Create` | בדיקות traversal, allowlist, גודל, RBAC ו-MCP | `<= 185` |

## 3. אבטחה (Zero-Trust)
- **Strict Sandbox Directory:** אימות `Path.resolve().is_relative_to(drop_root)` לפני כל קריאה או כתיבה.
- **Zero Executable Extensions:** חסימה קשיחה של סקריפטים וקבצי הרצה.
- **Metadata-Only Kafka Audit:** אירוע `file.relayed` מכיל רק `filename`, `extension`, `byte_size`, `sha256_prefix`, `direction`, `indexed`.
