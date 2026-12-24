# Design — `daily-memory-digest-and-conflict-inbox`

## 1. ארכיטקטורה וזרימת נתונים
```text
`memory_consolidation_service` (`conflict_resolver.py` -> open conflicts)
  -> `services/memory_consolidation_service/conflict_inbox.py`
       ├─ GET  /memory/conflicts (tenant-scoped digest)
       └─ POST /memory/conflicts/{id}/resolve (`keep_new | keep_old | forget`, RBAC)
  -> Publish `TOPIC_MEMORY_CONFLICT_RESOLVED` (`memory.conflict.resolved`, metadata-only)
  -> Consumers:
       ├─ Telegram `/memory conflicts` (`memory_commands.py` inline buttons)
       ├─ Control Plane (`web/control-plane/memory_conflicts.js`, DOM-only)
       └─ MCP #64 (`tools_memory_conflicts.py` -> `memory_conflict_review`)
```

## 2. מיפוי קבצים ותקרת 200 שורות
| קובץ | פעולה | אחריות יחידה | תקרת שורות |
|---|---|---|---|
| `shared/schemas_memory_conflicts.py` | `Create` | מודלי Pydantic v2 לתיבת הסתירות והכרעותיהן | `<= 80` |
| `shared/events_topics.py` | `Modify` | הוספת `TOPIC_MEMORY_CONFLICT_RESOLVED = "memory.conflict.resolved"` | `<= 160` |
| `shared/rbac_matrix.py` | `Modify` | רישום `memory_conflict_review` | `<= 195` |
| `services/memory_consolidation_service/conflict_inbox.py` | `Create` | שליפת סתירות והכרעה מבודדת לפי `tenant_id` | `<= 150` |
| `services/memory_consolidation_service/main.py` | `Modify` | חשיפת נתיבי `/memory/conflicts` | `<= 200` |
| `services/notification_service/services/memory_commands.py` | `Modify` | הוספת תת-פקודה `/memory conflicts` | `<= 200` |
| `web/control-plane/memory_conflicts.js` | `Create` | פאנל הכרעת סתירות DOM-only ללא `innerHTML` | `<= 140` |
| `services/mcp_server_service/tools_memory_conflicts.py` | `Create` | כלי MCP #64 `memory_conflict_review` | `<= 95` |
| `services/mcp_server_service/tools_registry_phase26.py` | `Modify` | רישום `memory_conflict_review` | `<= 110` |
| `tests/test_memory_conflict_inbox.py` | `Create` | בדיקות בידוד tenant, הכרעות, XSS/DOM-only ו-MCP #64 | `<= 180` |

## 3. אבטחה (Zero-Trust)
- **Strict Tenant Isolation:** כל שליפה והכרעה מאמתות התאמת `tenant_id` לפני עדכון.
- **Admin Gate on Forget:** פעולת `forget` מוגבלת ל-`admin` בלבד (תואם למדיניות `memory_forget_fact` ב-`policies.yaml`).
- **XSS-Safe UI:** איסור מוחלט על `innerHTML` ב-`web/control-plane/memory_conflicts.js`.
