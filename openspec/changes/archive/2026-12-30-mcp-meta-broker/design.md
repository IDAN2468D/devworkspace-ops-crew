# Design: Phase 41 — MCP Meta-Broker & Zero-Trust Federation Proxy (`mcp-meta-broker`)

## ארכיטקטורה וזרימת נתונים
```text
Telegram (/mcp [list | health | discover | call | register | remove] או טקסט חופשי)
  │
  ▼
notification-service (mcp_broker_commands.py [escaped HTML card + Inline buttons])
  │  ├── Read-Only (list_servers / health / discover_tools / invoke_read)
  │  │      └──► ops-agent-service (Agent #48 McpMetaBrokerAgent, domain=mcp_broker)
  │  │               │
  │  │               ▼
  │  │           mcp-server-service (MCP #87 mcp_meta_broker)
  │  │               ├──► mcp_broker_guard.py (SSRF/HTTPS + Anti-Shadowing + SHA-256 Pinning + Poisoning/PII Redact)
  │  │               └──► mcp_broker_client.py (Streamable HTTP JSON-RPC 2.0 / CI Mock, <=15s, <=32KB)
  │  │                        └── Credentials resolved via vault_secret_ref (saas_vault_manage)
  │  │
  │  └── State-Changing (propose_register_server [CRITICAL] / propose_remove_server [HIGH] / propose_invoke_write [HIGH|CRITICAL])
  │         └──► hitl-service (handlers_phase41.py + AuditLedgerSigner + dry_run_preview)
```

## מיפוי קבצים ומגבלת `<= 200 LOC`
כל מודול תחת `services/`, `shared/` ו-`evals/` חייב להישאר `<= 200 LOC` (נאכף ע"י `scripts/check_line_limits.py`):

| קובץ | סטטוס | אחריות | תקרת LOC |
|---|---|---|---|
| `shared/schemas_phase41_mcp_broker.py` | **חדש** | סכמות Pydantic v2 (`McpBrokerRequest`, `UpstreamServerRecord`, `UpstreamToolSummary`, `McpBrokerResult`, קבועי תקרה ו-Error Codes) | `<= 145` |
| `services/mcp_server_service/mcp_broker_guard.py` | **חדש** | הגנת SSRF/HTTPS/Private-IP, מניעת Tool Shadowing, אימות SHA-256 Schema Pinning (Rug-Pull), ניקוי Tool Poisoning/PII ועיטוף `<untrusted_data>` | `<= 175` |
| `services/mcp_server_service/mcp_broker_client.py` | **חדש** | לקוח Streamable HTTP JSON-RPC 2.0 תחום (`ping`, `tools/list`, `tools/call`) + Rate Limiter פר-tenant + תקרות `<= 15s` / `<= 32KB` + Mock דטרמיניסטי ל-CI | `<= 185` |
| `services/mcp_server_service/tools_mcp_broker.py` | **חדש** | כלי MCP `#87` (`mcp_meta_broker`), מאגר שרתים מבודד `tenant_id`, RBAC ובניית הצעות HITL | `<= 185` |
| `services/mcp_server_service/tools_registry_phase41.py` | **חדש** | רישום MCP `#87` ב-`TOOL_REGISTRY` (`86 -> 87` כלים) + `check_phase41_tool_role` + `PHASE41_STRICT_TENANT_TOOLS` | `<= 75` |
| `services/hitl_service/handlers_phase41.py` | **חדש** | Handlers מאושרים ל-`mcp_broker_register_server` (`CRITICAL`), `mcp_broker_remove_server` (`HIGH`) ו-`mcp_broker_invoke_write` (`HIGH`/`CRITICAL`) עם `AuditLedgerSigner` | `<= 160` |
| `services/ops_agent_service/agents_mcp_broker.py` | **חדש** | סוכן `#48` (`McpMetaBrokerAgent`) + חיבור דומיין `mcp_broker` ב-`domain_router.py` | `<= 135` |
| `services/notification_service/services/mcp_broker_commands.py` | **חדש** | פקודת טלגרם `/mcp` + פורמטר HTML מוגן XSS + כפתורי Inline | `<= 175` |
| `tests/test_phase41_mcp_broker.py` | **חדש** | טסטי unit + SSRF/Shadowing/Rug-Pull/Tool-Poisoning + Tenant Isolation + RBAC + HITL + Agent `#48` + Telegram `/mcp` | N/A |

## עקרונות Zero-Trust ואבטחה
- **HTTPS Public-Only & SSRF Guard:** חסימה קשיחה של `http://`, `stdio://`, `file://`, `localhost`, כתובות loopback (`127.0.0.0/8`, `::1`), RFC1918 (`10/8`, `172.16/12`, `192.168/16`) ו-Link-Local/Cloud Metadata (`169.254.169.254`) לפני כל קריאת רשת (`403 MCP_UPSTREAM_DENIED`).
- **Rug-Pull / Schema Pinning:** בזמן `register_server` או `discover_tools` מחושב `SHA-256` קנוני של רשימת הכלים והסכמות (`pinned_schema_hash`). אם שרת חיצוני משנה תיאור כלי או סכמה ללא אישור מחדש, הקריאה נחסמת ב-`409 MCP_SCHEMA_DRIFT` והשרת עובר אוטומטית לסטטוס `quarantined`.
- **Anti-Shadowing & Namespacing:** כל כלי חיצוני מזוהה תחת מרחב שם `ext::<server_id>::<tool_name>`, ונאסר על כלי חיצוני להתחזות לשם כלי מובנה ב-`TOOL_REGISTRY` (`403 MCP_TOOL_SHADOWING`).
- **Fail-Closed Write Classification:** רק כלים המסומנים במפורש כ-`readOnlyHint=true` ורשומים ב-allowlist של השרת רשאים לרוץ דרך `invoke_read`. כל כלי אחר מחויב ב-`propose_invoke_write` דרך `HITL v2`.
- **Vault-Only Credentials & Untrusted Output:** מפתחות אימות לשרתים חיצוניים מוזרקים אך ורק דרך `vault_secret_ref` (לעולם לא נשמרים או מודפסים בלוגים/טלגרם). כל תיאור כלי ופלט חיצוני עוברים ניקוי Prompt Injection, מיסוך סודות/PII ועיטוף ב-`<untrusted_data source="upstream_mcp:<server_id>">`.
- **No Legacy Edits:** `git diff --name-only app/` חייב להישאר ריק.
