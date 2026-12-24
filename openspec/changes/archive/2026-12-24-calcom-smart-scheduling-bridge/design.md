# Design — `calcom-smart-scheduling-bridge`

## 1. ארכיטקטורה וזרימת נתונים
```text
Telegram `/cal slots|book` / MCP #68 (`calcom_scheduling_bridge`)
  -> `services/mcp_server_service/tools_calcom.py`
  -> `services/ops_agent_service/mcp_connectors_phase28.py` (Cal.com Connector)
       - `action="slots"` -> Read-Only lookup (or `OFFLINE_FALLBACK=true` mock)
       - `action="book" | "reschedule"` ->
            1) Strip attendee PII from audit metadata
            2) Queue HITL `calcom_book_meeting` (`risk=HIGH`, `allow_auto_approve=false`)
            3) Return `{ok: true, hitl_required: true, booked: false}`
  -> Publish `TOPIC_MCP_CALCOM_BOOKING_REQUESTED` (`mcp.calcom.booking.requested`)
```

## 2. מיפוי קבצים ותקרת 200 שורות
| קובץ | פעולה | אחריות יחידה | תקרת שורות |
|---|---|---|---|
| `shared/schemas_phase28.py` | `Modify` | מודלי `CalcomSlotsRequest` / `CalcomBookingDraftRequest` | `<= 120` |
| `shared/events_topics.py` | `Modify` | הוספת `TOPIC_MCP_CALCOM_BOOKING_REQUESTED` | `<= 175` |
| `shared/rbac_matrix.py` | `Modify` | רישום הרשאות `calcom_scheduling_bridge` | `<= 200` |
| `services/ops_agent_service/mcp_connectors_phase28.py` | `Modify` | מחבר Cal.com (`slots` Read-Only + `book` HITL draft) | `<= 180` |
| `services/mcp_server_service/tools_calcom.py` | `Create` | כלי MCP #68 `calcom_scheduling_bridge` | `<= 115` |
| `services/mcp_server_service/tools_registry_phase28.py` | `Modify` | רישום `calcom_scheduling_bridge` (סה"כ 68 כלים) | `<= 95` |
| `services/mcp_server_service/tools_registry.py` | `Modify` | חיבור `tools_registry_phase28` ל-`TOOL_REGISTRY` | `<= 198` |
| `services/hitl_service/policies.yaml` | `Modify` | הוספת מדיניות `calcom_book_meeting` (`allow_auto_approve: false`) | `<= 220` |
| `services/notification_service/services/phase28_commands.py` | `Modify` | פקודות `/cal slots` ו-`/cal book` | `<= 140` |
| `tests/test_phase28_external_mcp_trio.py` | `Create` | בדיקות מלאות ל-MCP `#66`–`#68` | `<= 195` |

## 3. אבטחה (Zero-Trust)
- **Strict HITL Gate:** לעולם לא נקבעת פגישה חיצונית ללא אישור אנושי מפורש ב-`hitl_service`.
- **PII Stripping:** כתובות אימייל ומספרי טלפון של משתתפים אינם נשלחים ל-Kafka או ללוגים.
- **Tenant Isolation:** כל בקשה מסוננת לפי `tenant_id`.
