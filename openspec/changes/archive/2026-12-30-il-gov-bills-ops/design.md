# Design: Phase 42 — Israeli Bureaucracy, Bills & Appeals Ops (`il-gov-bills-ops`)

## ארכיטקטורה וזרימת נתונים
```text
Telegram (/bills [summary | parse | anomalies | renewals | appeal | save | send] או טקסט חופשי)
  │
  ▼
notification-service (il_bills_commands.py [escaped HTML card + Inline buttons])
  │  ├── Forbidden (pay / auto_pay / execute_payment / payment)
  │  │      └──► 403 IL_BILL_PAYMENT_FORBIDDEN (hard-deny בכל השכבות)
  │  ├── Read-Only (summary / parse / anomalies / renewals / appeal)
  │  │      └──► ops-agent-service (Agent #49 IsraelBillsAppealsAgent, domain=il_bills_ops)
  │  │               │
  │  │               ▼
  │  │           mcp-server-service (MCP #88 il_gov_bills_ops)
  │  │               ├──► il_bills_parser.py (Regex HE/EN, <=32KB, PII redact, <untrusted_data source="il_bill_doc">)
  │  │               └──► il_bills_analyzer.py (SQLite מקומי tenant_id, spike >=25% + duplicates, renewals 30/14/3, appeal draft)
  │  │
  │  └── State-Changing (save -> MEDIUM operator+ | send -> CRITICAL admin-only)
  │         └──► hitl-service (handlers_phase42.py + AuditLedgerSigner + dry_run_preview)
```

## מיפוי קבצים ומגבלת `<= 200 LOC`
כל מודול Python חדש או ערוך תחת `services/`, `shared/` ו-`evals/` חייב להישאר `<= 200 LOC` (נאכף ע"י `scripts/check_line_limits.py`):

| קובץ | סטטוס | אחריות | תקרת LOC |
|---|---|---|---|
| `shared/schemas_phase42_il_bills.py` | **חדש** | סכמות Pydantic v2 (`IlBillsRequest`, `ParsedIlBill`, `BillAnomaly`, `RenewalItem`, `IlBillsResult`), קבועי תקרה, enums ו-Error Codes | `<= 145` |
| `services/mcp_server_service/il_bills_parser.py` | **חדש** | `parse_il_bill` HE/EN (`<= 32KB`), מיסוך `[REDACTED_IL_ID]`/`[REDACTED_CARD]`/`[REDACTED_BANK_ACCOUNT]`, נטרול Prompt Injection, עיטוף `<untrusted_data source="il_bill_doc">` | `<= 175` |
| `services/mcp_server_service/il_bills_analyzer.py` | **חדש** | `detect_anomalies` (`>= 25.0%` + כפילויות), `list_renewals` (`30/14/3` ב-SQLite מבודד `tenant_id`), `draft_appeal_letter` (כולל הבהרה שאינו ייעוץ משפטי) | `<= 180` |
| `services/mcp_server_service/tools_il_bills.py` | **חדש** | כלי MCP `#88` (`il_gov_bills_ops`), חסימת `pay`/`auto_pay`/`execute_payment`/`payment` (`403 IL_BILL_PAYMENT_FORBIDDEN`), בידוד `tenant_id`, ייצוא `PHASE42_STRICT_TENANT_TOOLS` | `<= 180` |
| `services/mcp_server_service/tools_registry_phase42.py` | **חדש** | רישום MCP `#88` ב-`TOOL_REGISTRY` (`87 -> 88`) + `check_phase42_tool_role` + שילוב ב-`tools_registry.py` ו-`server.py` | `<= 75` |
| `services/hitl_service/handlers_phase42.py` | **חדש** | Handlers ל-`il_bills_save_record` (`MEDIUM`, `operator+`) ו-`il_bills_send_appeal` (`CRITICAL`, `admin`, `allow_auto_approve=False`, `ttl_seconds=600`, `AuditLedgerSigner`) + עדכון `policies.yaml` ו-`handlers.py` | `<= 150` |
| `services/ops_agent_service/agents_il_bills.py` | **חדש** | סוכן `#49` (`IsraelBillsAppealsAgent`) + ניתוב דומיין `il_bills_ops` דרך `domain_router_phase35.py` (שמירת `domain_router.py <= 200 LOC`) | `<= 130` |
| `services/notification_service/services/il_bills_commands.py` | **חדש** | פקודת טלגרם `/bills` (כולל כינויי `radar`/`urgent`) + כרטיסי HTML מוגני XSS + כפתורי Inline; הסרת צל `simple_cmds["/bills"]` ב-`command_router.py` וחיבור ב-`command_router_phase35.py`, `telegram.py`, `telegram_polling.py` | `<= 175` |
| `tests/test_phase42_il_bills.py` | **חדש** | בדיקות סכמות, parser, חריגות/כפילויות, חידושים, טיוטת ערעור, SQLite tenant isolation, חסימת תשלום, RBAC + HITL, Agent `#49`, Telegram `/bills` ועדכון מונה `87 -> 88` | N/A |

## הערה על `shared/events_topics_phase35.py` ו-`shared/rbac_phase35.py`
- הנושאים `TOPIC_IL_BILL_ANOMALY_DETECTED` (`"il.lifeops.bill.anomaly"`) ו-`TOPIC_IL_RENEWAL_ALERT` (`"il.lifeops.renewal.alert"`) כבר קיימים ב-`shared/events_topics.py`, ולכן אין צורך לשנות את `shared/events_topics_phase35.py`.
- הרשאות RBAC של MCP `#88` נאכפות במפורש ב-`services/mcp_server_service/tools_registry_phase42.py` וב-`services/hitl_service/handlers_phase42.py` (בדומה לתבנית Phase 41), כדי לא לחרוג מתקרת ה-200 שורות של `shared/rbac_matrix.py` (כרגע `195` שורות).

## עקרונות אבטחה ו-Zero-Trust
- **100% Free & Local:** SQLite מקומי ו-Mock דטרמיניסטי ב-CI, ללא סליקה וללא קריאות בתשלום.
- **No Automated Payments:** `pay`, `auto_pay`, `execute_payment`, `payment` חסומים בקשיחות עם `403 IL_BILL_PAYMENT_FORBIDDEN` בכל תפקיד (כולל `admin`).
- **Input Size & Injection Guard:** דחיית מסמכים מעל `32768` bytes ב-`413 IL_BILL_DOC_TOO_LARGE`, מיסוך `[REDACTED_IL_ID]`/`[REDACTED_CARD]`/`[REDACTED_BANK_ACCOUNT]`, ונטרול `</untrusted_data>`.
- **HITL v2 Non-Bypassable:** שמירה (`MEDIUM`, `operator+`) ושליחת ערעור (`CRITICAL`, `admin`, `allow_auto_approve=False`, `ttl_seconds=600`, `AuditLedgerSigner`).
- **No Legacy Edits:** `git diff --name-only app/` חייב להישאר ריק.
