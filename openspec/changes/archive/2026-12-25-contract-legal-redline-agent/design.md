# Design — `contract-legal-redline-agent` (Phase 34A)

## ארכיטקטורה וזרימת נתונים
```text
[Telegram: /contract <טקסט>  OR  PDF/Photo via document_ingestion_service]
        │
        ▼
[contract_commands.py] ──► [MCP Tool #76: contract_redline_audit] ──► [contract_analyzer.py]
                                         │                                    ├── <untrusted_data> Isolation
                                         │                                    ├── Risk Clauses (HE/EN) + Score 0-100
                                         │                                    ├── Counter-Clauses + Renewal Dates
                                         │                                    └── Mandatory Legal Disclaimer
                                         │
                                         └── (propose_counter_draft) ──► [HITL: contract_counter_draft (HIGH)]
```

## מיפוי קבצים ותקרת `<= 200 LOC`
| קובץ | פעולה | תקרת שורות צפויה | אחריות |
| :--- | :--- | :--- | :--- |
| `shared/schemas_phase34_contract.py` | חדש | `~120 LOC` | סכמות `ContractClauseFinding`, `ContractAuditRequest`, `ContractAuditReport`, `ContractRenewalReminderRequest` |
| `shared/events_topics.py` | עדכון | `<= 185 LOC` | הוספת `TOPIC_CONTRACT_AUDIT_COMPLETED = "contract.audit.completed"` |
| `shared/rbac_matrix.py` | עדכון | `<= 200 LOC` | רישום `contract_redline_audit` (`viewer` ל-Read-Only, `developer`/`admin` ל-counter-draft) |
| `services/ops_agent_service/contract_analyzer.py` | חדש | `~180 LOC` | מנוע זיהוי סעיפי סיכון דו-לשוני, ניקוד `0–100`, ניסוח חלופי, חילוץ תאריכי חידוש והבהרה משפטית |
| `services/ops_agent_service/agents_contract.py` | חדש | `~115 LOC` | סוכן `#38` (`ContractRedlineAgent`) וחיווט ב-`domain_router.py` |
| `services/mcp_server_service/tools_contract.py` | חדש | `~135 LOC` | מימוש MCP Tool `#76` (`audit_text`, `extract_deadlines`, `propose_counter_draft`) |
| `services/mcp_server_service/tools_registry_phase34.py` | חדש | `~95 LOC` | רישום כלי Phase 34 (`#76`, ובהמשך `#77`) וצירוף ל-`tools_registry.py` |
| `services/hitl_service/policies.yaml` | עדכון | YAML | הוספת `contract_counter_draft` (`HIGH`, `allow_auto_approve: false`, `ttl_seconds: 900`) |
| `services/notification_service/services/contract_commands.py` | חדש | `~155 LOC` | פקודת `/contract` עם כרטיס RTL, הבהרה משפטית ו-`try/except` מלא |
| `services/{notification,mcp_server,ops_agent}_service/Dockerfile` | עדכון | Dockerfile | העתקת מודולי `contract_analyzer.py`, `tools_contract.py`, `contract_commands.py` |
| `tests/test_phase34_contract_redline.py` | חדש | `~190 LOC` | בדיקות חוזי שכירות/עבודה בעברית/אנגלית, Injection, HITL, MCP `#76` ו-`/contract` |

## אבטחה, Guardrails ו-Observability
- **Indirect Prompt Injection:** תוכן החוזה עטוף תמיד ב-`<untrusted_data source="contract_doc">`.
- **Mandatory Legal Disclaimer:** כל תוצאה כוללת הבהרה ברורה שאין מדובר בייעוץ משפטי.
- **Zero Auto-Execution:** שום טיוטת תגובה או מייל לא נשלחים בלי אישור HITL (`allow_auto_approve: false`).
- **אפס שינויים ב-`app/`:** המונולית המורשת נשמרת ללא עריכות.
