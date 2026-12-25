# Design: Phase 38 — Autonomous Browser-Use Agent (`autonomous-browser-use-agent`)

## ארכיטקטורה וזרימת נתונים
```text
Telegram (/browse <task> או טקסט חופשי)
  │
  ▼
notification-service (browse_commands.py + telegram_formatter.py [HTML comparison card])
  │  ├── Read-Only (search / extract / compare) ──► ops-agent-service (Agent #45 AutonomousBrowserAgent)
  │  │                                                   │
  │  │                                                   ▼
  │  │                                            mcp-server-service (MCP #84 autonomous_browser_use)
  │  │                                                   │
  │  │                                                   ▼
  │  │                                            browser_use_executor.py (Playwright / Offline CI Mock)
  │  │
  │  └── State-Changing (submit_form / PC handoff) ──► hitl-service (CRITICAL + AuditLedgerSigner)
  │                                                         └── optional handoff -> /autopilot (PC Bridge)
```

## מיפוי קבצים ומגבלת `<= 200 LOC`
כל מודול תחת `services/`, `shared/` ו-`evals/` חייב להישאר `<= 200 LOC` (נאכף ע"י `scripts/check_line_limits.py`):

| קובץ | סטטוס | אחריות | תקרת LOC |
|---|---|---|---|
| `shared/schemas_phase38_browser.py` | **חדש** | סכמות Pydantic v2 (`BrowserTaskRequest`, `BrowserOfferItem`, `BrowserTaskResult`, מגבלות `<= 8` צעדים / `<= 3` אתרים / `<= 30s`) | `<= 140` |
| `services/local_pc_bridge/browser_use_executor.py` | **חדש** | מנוע Playwright תחום (`navigate`, `search`, `extract`, `compare`) + Mock דטרמיניסטי ל-CI + ולידציית HTTPS/SSRF/Hard-Deny | `<= 185` |
| `services/mcp_server_service/tools_browser_use.py` | **חדש** | כלי MCP `#84` (`autonomous_browser_use`: `compare`, `browse`, `status`, `propose_submit`) + RBAC + tenant isolation | `<= 175` |
| `services/mcp_server_service/tools_registry_phase38.py` | **חדש** | רישום MCP `#84` ב-`TOOL_REGISTRY` (`84` כלים סה"כ) | `<= 60` |
| `services/ops_agent_service/agents_browser_use.py` | **חדש** | סוכן `#45` (`AutonomousBrowserAgent`) + חיבור ל-`domain_router.py` (`browser_ops`) | `<= 130` |
| `services/hitl_service/handlers_phase38.py` | **חדש** | Handler `CRITICAL` ל-`browser_use_submit_action` (`allow_auto_approve=False`, `ttl=600s`, `AuditLedgerSigner`) | `<= 130` |
| `services/notification_service/services/browse_commands.py` | **חדש** | פקודת טלגרם `/browse [compare | status | <task>]` + כרטיס HTML השוואתי + כפתור handoff ל-`/autopilot` | `<= 165` |
| `tests/test_phase38_browser_use.py` | **חדש** | טסטי unit + RBAC + SSRF/Hard-Deny + Prompt-Injection + Telegram `/browse` | N/A |

## עקרונות Zero-Trust ואבטחה
- **Read-Only Default:** משימות `compare` / `browse` / `extract` לעולם אינן משנות מצב חיצוני ואינן שומרות Cookies בין ריצות (Ephemeral Browser Context).
- **SSRF & Hard Deny Guard:** שימוש חוזר ב-`validate_safe_https_url` וב-`check_hard_deny_window` לפני כל ניווט ואחרי כל redirect.
- **Untrusted DOM Isolation:** כל טקסט שנשאב מאתר חיצוני עובר `redact_screen_pii` ועיטוף `<untrusted_data source="web_browser">` לפני הגעה ל-LLM.
- **No Legacy Edits:** `git diff --name-only app/` חייב להישאר ריק.
