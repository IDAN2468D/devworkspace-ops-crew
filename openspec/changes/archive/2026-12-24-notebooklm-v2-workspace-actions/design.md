# Design — `notebooklm-v2-workspace-actions`

## 1. ארכיטקטורה וזרימת נתונים
```text
Telegram `/nb list | add <url> | audio <id> | note <text>` / MCP #69 (`notebooklm_workspace_actions`)
  -> `services/mcp_server_service/tools_notebooklm_v2.py`
  -> `services/ops_agent_service/notebooklm_v2_connector.py`
       - `action="list"` -> Read-Only notebook list via `MCP_NOTEBOOKLM_URL` (or `OFFLINE_FALLBACK=true` mock)
       - `action="add_source"` -> Strict `https://` URL check -> HITL `notebooklm_add_source` (`hitl_required=True`, `executed=False`)
       - `action="audio"` -> Validate `notebook_id` -> HITL `notebooklm_generate_audio` (`hitl_required=True`, `executed=False`)
       - `action="note"` -> PII redaction + length guard -> HITL `notebooklm_save_note` (`hitl_required=True`, `executed=False`)
  -> Publish `TOPIC_MCP_NOTEBOOKLM_ACTION_REQUESTED` (`mcp.notebooklm.action.requested`, PII-stripped)
```

## 2. מיפוי קבצים ותקרת 200 שורות
| קובץ | פעולה | אחריות יחידה | תקרת שורות |
|---|---|---|---|
| `shared/schemas_notebooklm_v2.py` | `Create` | מודלי Pydantic v2 לרשימת מחברות וטיוטות פעולה | `<= 95` |
| `shared/events_topics.py` | `Modify` | הוספת `TOPIC_MCP_NOTEBOOKLM_ACTION_REQUESTED` | `<= 180` |
| `shared/rbac_matrix.py` | `Modify` | רישום הרשאות `notebooklm_workspace_actions` | `<= 200` |
| `services/ops_agent_service/notebooklm_v2_connector.py` | `Create` | לוגיקת `list`, `add_source`, `audio`, `note` + PII + `https://` | `<= 175` |
| `services/mcp_server_service/tools_notebooklm_v2.py` | `Create` | כלי MCP `#69` (`notebooklm_workspace_actions`) | `<= 125` |
| `services/mcp_server_service/tools_registry_phase29.py` | `Create` | רישום כלי Phase 29 (`#69`) | `<= 75` |
| `services/mcp_server_service/tools_registry.py` | `Modify` | חיבור `tools_registry_phase29` ל-`TOOL_REGISTRY` (`68 -> 69`) | `<= 200` |
| `services/hitl_service/policies.yaml` | `Modify` | 3 מדיניות HITL (`allow_auto_approve: false`) | `<= 235` |
| `services/notification_service/services/notebooklm_v2_commands.py` | `Create` | פקודות `/nb list`, `/nb add`, `/nb audio`, `/nb note` | `<= 125` |
| `tests/test_notebooklm_v2_actions.py` | `Create` | בדיקות `list`, `add_source`, `audio`, `note`, `400`/`403`/`422` ו-MCP `#69` | `<= 185` |

## 3. אבטחה (Zero-Trust)
- **Strict HITL Gate:** כל פעולת כתיבה (`add_source`, `audio`, `note`) מחזירה `hitl_required=True`, `executed=False`, `allow_auto_approve=False`.
- **URL Validation:** חסימת כל פרוטוקול שאינו `https://` (`javascript:`, `file:`, `data:`, `http:`).
- **PII & Secret Redaction:** ניקוי ת"ז, אימיילים, טלפונים ומפתחות סביבה לפני לוגים ו-Kafka.
- **Zero Destructive Actions:** אין תמיכה במחיקת מחברות או מקורות; `delete_*` נחסם ב-`400 INVALID_ACTION`.
