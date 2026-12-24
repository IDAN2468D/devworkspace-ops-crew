# Design — `israel-lifeops-smart-bills-and-gov-radar`

## 1. ארכיטקטורה וזרימת נתונים
```text
Document / Email / Telegram `/bills` / MCP #65 (`israel_lifeops_radar`)
  -> `services/israel_lifeops_service/main.py` (`:8013`)
     - `POST /api/v1/il/bills/ingest`
     - `GET  /api/v1/il/bills/radar`
     - `POST /api/v1/il/bills/draft-dispute`
  -> `services/israel_lifeops_service/bills_radar.py`
       1) Tenant-scoped `bill_sha256` idempotency check
       2) Israeli provider & category normalization (`arnona|electricity|water|car_insurance|car_test|passport|drivers_license`)
       3) Rolling 3-period baseline & `> 25%` anomaly detector
       4) Renewal deadline classifier (`overdue|urgent_7d|upcoming_30d|ok`)
       5) PII redactor (9-digit IL ID, PAN, bank account) + `<untrusted_data>` wrapper
       6) Hebrew dispute/inquiry draft generator (`hitl_required=True`, `sent=False`)
  -> Kafka Events (PII-stripped):
       - `TOPIC_IL_BILL_ANOMALY_DETECTED` (`il.lifeops.bill.anomaly`)
       - `TOPIC_IL_RENEWAL_ALERT` (`il.lifeops.renewal.alert`)
  -> `notification_service` (`/bills` command + Hebrew alert formatter)
  -> `hitl_service` (human approval gate before any outbound email/message)
```

## 2. מיפוי קבצים ותקרת 200 שורות
| קובץ | פעולה | אחריות יחידה | תקרת שורות |
|---|---|---|---|
| `shared/schemas_israel_bills.py` | `Create` | מודלי Pydantic v2 לחשבונות, חידושים, חריגות וטיוטות ערעור | `<= 95` |
| `shared/events_topics.py` | `Modify` | הוספת `TOPIC_IL_BILL_ANOMALY_DETECTED` ו-`TOPIC_IL_RENEWAL_ALERT` | `<= 165` |
| `shared/rbac_matrix.py` | `Modify` | רישום הרשאות `israel_lifeops_radar` | `<= 200` |
| `services/israel_lifeops_service/bills_radar.py` | `Create` | מנוע אינג'סט, זיהוי חריגות (`>25%`), חישוב חידושים, מיסוך PII וטיוטות עברית | `<= 175` |
| `services/israel_lifeops_service/main.py` | `Modify` | חשיפת 3 נקודות הקצה `/api/v1/il/bills/{ingest,radar,draft-dispute}` | `<= 160` |
| `services/notification_service/services/bills_commands.py` | `Create` | פקודת `/bills` ועיצוב התראות חריגה/חידוש בטלגרם | `<= 115` |
| `services/mcp_server_service/tools_israel_bills_radar.py` | `Create` | מימוש כלי MCP #65 (`israel_lifeops_radar`) | `<= 115` |
| `services/mcp_server_service/tools_registry_phase27.py` | `Create` | רישום כלי MCP של Phase 27 (`israel_lifeops_radar` #65) | `<= 85` |
| `services/mcp_server_service/tools_registry.py` | `Modify` | חיבור `tools_registry_phase27` ל-`TOOL_REGISTRY` | `<= 195` |
| `tests/test_israel_bills_radar.py` | `Create` | בדיקות יחידה ואינטגרציה: כפילות, חריגת `>25%`, חידושים, מיסוך PII, 404 ו-MCP #65 | `<= 185` |

## 3. אבטחה ו-Zero-Trust Guardrails
- **HITL Gate קשיח:** `draft-dispute` מייצר טיוטה בלבד (`hitl_required=True`, `sent=False`). כל שליחה עתידית דורשת אישור אנושי מפורש ב-`hitl_service`.
- **PII Redaction:** מחיקה אוטומטית של מספרי ת"ז (9 ספרות), מספרי כרטיס אשראי (13–19 ספרות) ומספרי חשבון בנק לפני החזרת מטא-דאטה או פרסום ל-Kafka.
- **Prompt Injection Defense:** טקסט גולמי מחשבונות/מיילים נעטף ב-`<untrusted_data>` ומוגבל באורך.
- **Tenant Isolation:** כל אחסון ושאילתה מסוננים לפי `tenant_id`.
- **Legacy Freeze:** אפס שינויים תחת `app/`.
