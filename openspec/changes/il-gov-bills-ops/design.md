# Design: Phase 42 — Israel Gov, Bills & Appeals Autopilot (`il-gov-bills-ops`)

## ארכיטקטורה וזרימת נתונים
```text
Telegram (/bills [summary | renewals | anomalies | parse | appeal] או טקסט חופשי)
  │
  ▼
notification-service (il_bills_commands.py [escaped HTML card + Inline buttons])
  │  ├── Read-Only (summary / renewals / anomalies / parse_il_bill / draft_appeal_letter)
  │  │      └──► ops-agent-service (Agent #49 IsraelBillsAppealsAgent, domain=il_bills_ops)
  │  │               │
  │  │               ▼
  │  │           mcp-server-service (MCP #88 il_gov_bills_ops)
  │  │               ├──► il_bills_parser.py (Regex/OCR extraction + IL ID/Card PII Redaction + <untrusted_data>)
  │  │               └──► il_bills_analyzer.py (Anomaly >=25% / Duplicate detector + Renewal countdown)
  │  │
  │  └── State-Changing (propose_save_bill [MEDIUM] / propose_send_appeal [CRITICAL])
  │         └──► hitl-service (handlers_phase42.py + AuditLedgerSigner + dry_run_preview)
```

## מיפוי קבצים ומגבלת `<= 200 LOC`
כל מודול תחת `services/`, `shared/` ו-`evals/` חייב להישאר `<= 200 LOC` (נאכף ע"י `scripts/check_line_limits.py`):

| קובץ | סטטוס | אחריות | תקרת LOC |
|---|---|---|---|
| `shared/schemas_phase42_il_bills.py` | **חדש** | סכמות Pydantic v2 (`IlBillsRequest`, `ParsedIlBill`, `BillAnomaly`, `RenewalItem`, `IlBillsResult`, קטגוריות ספקים וקבועי סף) | `<= 145` |
| `services/mcp_server_service/il_bills_parser.py` | **חדש** | חילוץ שדות מחשבונות ישראליים (`parse_il_bill`), מיסוך PII (ת"ז ישראלית, כרטיסי אשראי, חשבון בנק), ניקוי Prompt Injection ועיטוף `<untrusted_data source="il_bill_doc">` | `<= 175` |
| `services/mcp_server_service/il_bills_analyzer.py` | **חדש** | זיהוי קפיצות חיוב (`>= 25%`) וכפילויות (`detect_anomalies`), חישוב חידושים קרובים (`list_renewals`) וניסוח טיוטת ערעור רשמית (`draft_appeal_letter`) | `<= 180` |
| `services/mcp_server_service/tools_il_bills.py` | **חדש** | כלי MCP `#88` (`il_gov_bills_ops`), מאגר מבודד `tenant_id`, בדיקות RBAC ובניית הצעות HITL | `<= 180` |
| `services/mcp_server_service/tools_registry_phase42.py` | **חדש** | רישום MCP `#88` ב-`TOOL_REGISTRY` (`87 -> 88` כלים) + `check_phase42_tool_role` + `PHASE42_STRICT_TENANT_TOOLS` | `<= 75` |
| `services/hitl_service/handlers_phase42.py` | **חדש** | Handlers מאושרים ל-`il_bills_save_record` (`MEDIUM`, `operator+`) ו-`il_bills_send_appeal` (`CRITICAL`, `admin`, `AuditLedgerSigner`) | `<= 150` |
| `services/ops_agent_service/agents_il_bills.py` | **חדש** | סוכן `#49` (`IsraelBillsAppealsAgent`) + חיבור דומיין `il_bills_ops` ב-`domain_router.py` | `<= 130` |
| `services/notification_service/services/il_bills_commands.py` | **חדש** | פקודת טלגרם `/bills` + פורמטר HTML מוגן XSS + כפתורי Inline | `<= 175` |
| `tests/test_phase42_il_bills.py` | **חדש** | טסטי unit + PII/Prompt-Injection + Anomaly/Renewal + RBAC + HITL + Agent `#49` + Telegram `/bills` | N/A |

## עקרונות Zero-Trust ואבטחה
- **Strict IL PII Redaction:** מספרי תעודת זהות ישראליים (9 ספרות), מספרי כרטיס אשראי (16 ספרות) ומספרי חשבון בנק ממוסכים אוטומטית (`***REDACTED***`) לפני עיבוד LLM, שמירה בלוג או שליחה לטלגרם.
- **Untrusted Bill Documents:** קובצי PDF/טקסט של חשבונות יכולים להכיל Prompt Injection — כל תוכן מסמך עובר escaping של תגי סגירה ונעטף ב-`<untrusted_data source="il_bill_doc">`.
- **No Auto-Payment Guard:** כל בקשה הכוללת `pay_bill` או העברת פרטי תשלום נחסמת קשיח ב-`403 IL_BILL_PAYMENT_FORBIDDEN`.
- **HITL CRITICAL Appeals:** ניסוח הערעור הוא Read-Only (`executed_write=False`), אך שליחת פנייה בפועל מחייבת `admin` + `HITL CRITICAL` (`allow_auto_approve=False`, `ttl_seconds=600`, `AuditLedgerSigner`).
- **No Legacy Edits:** `git diff --name-only app/` חייב להישאר ריק.
