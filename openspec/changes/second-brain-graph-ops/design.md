# Design: Phase 43 — Second Brain & Personal Knowledge Graph MCP (`second-brain-graph-ops`)

## ארכיטקטורה וזרימת נתונים
```text
Telegram (/brain [query | path | digest | contradictions | ingest] או טקסט חופשי)
  │
  ▼
notification-service (brain_commands.py [escaped HTML card + Inline buttons])
  │  ├── Read-Only (query_graph / graph_traverse / find_contradictions / weekly_digest)
  │  │      └──► ops-agent-service (Agent #50 SecondBrainGraphAgent, domain=second_brain)
  │  │               │
  │  │               ▼
  │  │           mcp-server-service (MCP #89 second_brain_graph_ops)
  │  │               ├──► brain_ingest_guard.py (HTTPS/SSRF guard + PII/Prompt-Injection sanitizer + <untrusted_data>)
  │  │               └──► brain_graph_store.py (Tenant-isolated SQLite Graph + bounded BFS <=3 hops / <=50 nodes)
  │  │
  │  └── State-Changing (propose_ingest_source [MEDIUM] / propose_merge_nodes [HIGH] / propose_prune_subgraph [CRITICAL])
  │         └──► hitl-service (handlers_phase43.py + AuditLedgerSigner + dry_run_preview)
```

## מיפוי קבצים ומגבלת `<= 200 LOC`
כל מודול תחת `services/`, `shared/` ו-`evals/` חייב להישאר `<= 200 LOC` (נאכף ע"י `scripts/check_line_limits.py`):

| קובץ | סטטוס | אחריות | תקרת LOC |
|---|---|---|---|
| `shared/schemas_phase43_second_brain.py` | **חדש** | סכמות Pydantic v2 (`SecondBrainRequest`, `GraphNode`, `GraphEdge`, `GraphPathResult`, `SecondBrainResult`, קבועי תקרה ו-Error Codes) | `<= 145` |
| `services/mcp_server_service/brain_ingest_guard.py` | **חדש** | אימות `https` ציבורי וחסימת SSRF (`403 BRAIN_SOURCE_DENIED`), תקרת `<= 32KB`, מיסוך PII/סודות, ניקוי Prompt Injection ועיטוף `<untrusted_data source="brain_source">` | `<= 170` |
| `services/mcp_server_service/brain_graph_store.py` | **חדש** | שכבת SQLite Knowledge Graph מבודדת `tenant_id` (`nodes`/`edges`), חיפוש BFS תחום (`<= 3` hops, `<= 50` צמתים), זיהוי סתירות וסיכום שבועי | `<= 185` |
| `services/mcp_server_service/tools_second_brain.py` | **חדש** | כלי MCP `#89` (`second_brain_graph_ops`), בדיקות RBAC, אימות עומק גרף ובניית הצעות HITL | `<= 180` |
| `services/mcp_server_service/tools_registry_phase43.py` | **חדש** | רישום MCP `#89` ב-`TOOL_REGISTRY` (`88 -> 89` כלים) + `check_phase43_tool_role` + `PHASE43_STRICT_TENANT_TOOLS` | `<= 75` |
| `services/hitl_service/handlers_phase43.py` | **חדש** | Handlers מאושרים ל-`brain_ingest_source` (`MEDIUM`), `brain_merge_nodes` (`HIGH`) ו-`brain_prune_subgraph` (`CRITICAL`, `admin`, `AuditLedgerSigner`) | `<= 155` |
| `services/ops_agent_service/agents_second_brain.py` | **חדש** | סוכן `#50` (`SecondBrainGraphAgent`) + חיבור דומיין `second_brain` ב-`domain_router.py` | `<= 130` |
| `services/notification_service/services/brain_commands.py` | **חדש** | פקודת טלגרם `/brain` + פורמטר HTML מוגן XSS + כפתורי Inline | `<= 175` |
| `tests/test_phase43_second_brain.py` | **חדש** | טסטי unit + SSRF/Prompt-Injection + Multi-hop BFS + Tenant Isolation + Contradictions + RBAC + HITL + Agent `#50` + Telegram `/brain` | N/A |

## עקרונות Zero-Trust ואבטחה
- **HTTPS Public-Only & SSRF Guard:** קליטת לינקים/YouTube מאושרת ל-`https` ציבורי בלבד עם חסימת `http`, `file`, `localhost`, RFC1918 ו-Link-Local/Metadata (`403 BRAIN_SOURCE_DENIED`).
- **Bounded Traversal (Anti-DoS):** כל שאילתת `graph_traverse` מוגבלת ל-`max_depth <= 3` ועד `50` צמתים בתשובה (`400 BRAIN_DEPTH_EXCEEDED`), למניעת פיצוץ קומבינטורי.
- **Strict Tenant Isolation:** כל צומת וקשת משויכים ל-`tenant_id`; שאילתה של tenant אחד לעולם אינה חושפת צמתים או קשרים של tenant אחר.
- **Untrusted External Knowledge:** תמלולי YouTube ומאמרים מהרשת עוברים ניקוי Prompt Injection, מיסוך סודות/PII ועיטוף `<untrusted_data source="brain_source">`.
- **No Legacy Edits:** `git diff --name-only app/` חייב להישאר ריק.
