# Design — `smart-clipboard-relay`

## 1. ארכיטקטורה וזרימת נתונים
```text
Telegram `/clip get | set <text> | send phone|pc`
  -> notification_service (`command_router.py` -> `clipboard_commands.py`)
  -> Admin RBAC (`resolve_pc_admin_role`) + PII/Secret Guard (`mask_pii_and_secrets` + deny patterns)
  -> `local_pc_bridge` (`clipboard_router.py` -> `clipboard_executors.py`, HMAC on 127.0.0.1:8787)
       ├─ GET  /pc/clipboard      -> read text (masked, <= 8192 chars, offline mock supported)
       └─ POST /pc/clipboard      -> write text (blocked if raw secret detected)
  -> Volatile TTL Store (600s default, never written to disk/DB)
  -> Publish `TOPIC_CLIPBOARD_RELAYED` (`clipboard.relayed`, metadata only — NO raw text in Kafka!)
```

## 2. מיפוי קבצים ותקרת 200 שורות
| קובץ | פעולה | אחריות יחידה | תקרת שורות |
|---|---|---|---|
| `shared/schemas_clipboard.py` | `Create` | מודלי Pydantic v2 ל-Clipboard Relay | `<= 85` |
| `shared/events_topics.py` | `Modify` | הוספת `TOPIC_CLIPBOARD_RELAYED = "clipboard.relayed"` | `<= 130` |
| `shared/rbac_matrix.py` | `Modify` | רישום `clipboard_relay` (Admin-only לכתיבה/שליחה) | `<= 175` |
| `services/local_pc_bridge/clipboard_executors.py` | `Create` | לוגיקת קריאה/כתיבה, מיסוך סודות, תקרת `8192` תווים ו-TTL | `<= 140` |
| `services/local_pc_bridge/clipboard_router.py` | `Create` | נתיבי `/pc/clipboard` (GET/POST) מוגנים ב-HMAC | `<= 60` |
| `services/local_pc_bridge/main.py` | `Modify` | `bridge_app.include_router(clipboard_router)` בלבד | `<= 200` |
| `services/notification_service/services/clipboard_commands.py` | `Create` | `/clip get \| set \| send` + `admin` RBAC + פרסום metadata ל-Kafka | `<= 165` |
| `services/notification_service/services/command_router.py` | `Modify` | חיווט `/clip` (שמירה על `<= 200 LOC`) | `<= 200` |
| `services/mcp_server_service/tools_clipboard.py` | `Create` | כלי MCP #53 `clipboard_relay` | `<= 110` |
| `services/mcp_server_service/tools_registry_phase24.py` | `Modify` | רישום `clipboard_relay` | `<= 100` |
| `tests/test_smart_clipboard_relay.py` | `Create` | בדיקות RBAC, חסימת סודות, TTL, HMAC ו-MCP | `<= 190` |

## 3. אבטחה (Zero-Trust)
- **No Raw Content in Audit/Kafka:** אירוע `clipboard.relayed` כולל רק `action`, `source_device`, `target_device`, `char_count`, `redacted`, `sha256_prefix` — לעולם לא את התוכן עצמו.
- **Hard Secret Block:** דפוסי `sk-`, `ghp_`, `AIza`, `AKIA`, `BEGIN PRIVATE KEY`, `Bearer ` נחסמים או ממוסכים (`redacted=True`, `blocked` לכתיבה ל-Clipboard).
- **Volatile Memory Only:** תוכן ה-Relay נשמר בזיכרון עם TTL של `600s` ונמחק אוטומטית.
