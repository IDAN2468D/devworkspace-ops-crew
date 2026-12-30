# Design: Phase 43 — Second Brain & Knowledge Graph (`second-brain-graph-ops`)

## ארכיטקטורה וזרימת נתונים
```text
Telegram (/brain [query | path | ingest | contradictions | digest | merge | prune] או טקסט חופשי)
  │
  ▼
notification-service (brain_commands.py [escaped HTML card + Inline buttons])
  │  ├── Read-Only (query / path / contradictions / digest -> viewer+)
  │  │      └──► ops-agent-service (Agent #50 SecondBrainGraphAgent, domain=second_brain)
  │  │               │  (מעביר caller_role + tenant_id)
  │  │               ▼
  │  │           mcp-server-service (MCP #89 second_brain_graph_ops)
  │  │               ├──► brain_ingest_guard.py (HTTPS ציבורי בלבד, <=32KB, SSRF 403, PII/Secret redact, <untrusted_data source="brain_source">)
  │  │               └──► brain_graph_store.py (SQLite מקומי tenant_id, BFS depth<=3 / nodes<=50, contradictions, weekly_digest)
  │  │
  │  └── State-Changing (ingest -> MEDIUM operator+ | merge -> HIGH operator+ | prune -> CRITICAL admin-only)
  │         └──► hitl-service (handlers_phase43.py + AuditLedgerSigner + dry_run_preview, allow_auto_approve=False)
```

## מיפוי קבצים ומגבלת `<= 200 LOC`
כל מודול Python חדש או ערוך תחת `services/`, `shared/` ו-`evals/` חייב להישאר `<= 200 LOC` (נאכף ע"י `scripts/check_line_limits.py`):

| קובץ | סטטוס | אחריות | תקרת LOC |
|---|---|---|---|
| `shared/schemas_phase43_second_brain.py` | **חדש** | סכמות Pydantic v2 (`SecondBrainRequest`, `GraphNode`, `GraphEdge`, `GraphPathResult`, `SecondBrainResult`), קבועים, `SecondBrainError`, `wrap_untrusted_brain_text` ומיפוי `BRAIN_ERROR_STATUS` | `<= 145` |
| `services/mcp_server_service/brain_ingest_guard.py` | **חדש** | אימות `https://` ציבורי וחסימת SSRF/IP פרטי (`403 BRAIN_SOURCE_DENIED`), אכיפת `MAX_SOURCE_BYTES=32768`, מיסוך סודות/PII ישראלי, נטרול Prompt Injection ועיטוף `<untrusted_data source="brain_source">` | `<= 170` |
| `services/mcp_server_service/brain_graph_store.py` | **חדש** | גרף ידע מקומי ב-SQLite (`nodes`, `edges`), בידוד `tenant_id`, חיפוש BFS מוגבל (`MAX_DEPTH=3` / `MAX_NODES=50`), `find_contradictions`, `weekly_digest`, `merge_nodes`, `prune_subgraph` | `<= 185` |
| `services/mcp_server_service/tools_second_brain.py` | **חדש** | כלי MCP `#89` (`second_brain_graph_ops`) עם `caller_role="viewer"`, אכיפת RBAC/HITL v2 (`executed_write=False`), ייצוא `PHASE43_STRICT_TENANT_TOOLS` ו-`get_brain_store` | `<= 180` |
| `services/mcp_server_service/tools_registry_phase43.py` | **חדש** | רישום MCP `#89` ב-`TOOL_REGISTRY` (`88 -> 89`), `PHASE43_STRICT_TENANT_TOOLS`, `PHASE43_TOOL_SPECS`, `check_phase43_tool_role` + חיווט ב-`tools_registry.py` ו-`server.py` | `<= 75` |
| `services/hitl_service/handlers_phase43.py` | **חדש** | Handlers עצמאיים ל-`brain_ingest_source` (`MEDIUM`, `ttl=900`, `operator+`), `brain_merge_nodes` (`HIGH`, `ttl=900`, `operator+`), ו-`brain_prune_subgraph` (`CRITICAL`, `ttl=600`, `admin`, `allow_auto_approve=False`, `AuditLedgerSigner`) + עדכון `policies.yaml`, `handlers.py` ו-`Dockerfile` | `<= 155` |
| `services/ops_agent_service/agents_second_brain.py` | **חדש** | סוכן `#50` (`SecondBrainGraphAgent`), זיהוי כוונות HE/EN, הפעלת MCP `#89` עם `caller_role` ו-`tenant_id`, חיווט ב-`domain_router_phase35.py` ו-`Dockerfile` | `<= 130` |
| `services/notification_service/services/brain_commands.py` | **חדש** | פקודת טלגרם `/brain [query \| path \| ingest \| contradictions \| digest \| merge \| prune]` עם כרטיסי HTML מוגני XSS וכפתורי Inline | `<= 175` |
| `tests/test_phase43_second_brain.py` | **חדש** | בדיקות סכמות, SSRF/PII guard, בידוד `tenant_id` ב-SQLite, BFS `MAX_DEPTH`/`MAX_NODES`, סתירות, digest, RBAC/HITL, Agent `#50`, Telegram `/brain` ועדכון מונה `88 -> 89` | N/A |

## אילוצי שורות בקבצי חיווט קיימים
- `shared/rbac_matrix.py` עומד על `194 LOC` -> אין לערוך אותו; הרשאות Phase 43 נאכפות במפורש ב-`tools_registry_phase43.py` וב-`handlers_phase43.py`.
- `services/mcp_server_service/tools_registry.py` עומד על `196 LOC` -> חיווט מינימלי ל-`tools_registry_phase43.py` תוך שמירה על `<= 200 LOC`.
- `services/mcp_server_service/server.py` עומד על `194 LOC` -> הוספת `*mcp_tools.PHASE43_STRICT_TENANT_TOOLS` תוך שמירה על `<= 200 LOC`.
- `services/ops_agent_service/domain_router.py` עומד על `200 LOC` -> ניתוב `second_brain` מתבצע דרך `domain_router_phase35.py` בלבד ללא חריגה.

## עקרונות אבטחה ו-Zero-Trust
- **100% Free & Local:** SQLite מקומי ו-Mock דטרמיניסטי ל-CI, ללא Neo4j ענני או שירותים בתשלום.
- **SSRF Defense:** דחיית כל URL שאינו `https://` ציבורי עם `403 BRAIN_SOURCE_DENIED` (כולל IP פרטי, Loopback, Link-Local ו-Metadata).
- **Bounded Graph Traversal:** `MAX_DEPTH = 3` (`400 BRAIN_DEPTH_EXCEEDED`) ו-`MAX_NODES = 50` למניעת DoS של גרפים עמוקים.
- **Strict Tenant Isolation:** `tenant_id` הוא שדה סינון חובה בכל פעולת SQLite.
- **Untrusted Data & Redaction:** מיסוך מפתחות API/ת"ז/כרטיסי אשראי/בנק ועיטוף ב-`<untrusted_data source="brain_source">` עם בריחה של תגיות סגירה.
- **HITL v2 Non-Bypassable:** `ingest` (`MEDIUM`), `merge` (`HIGH`), `prune` (`CRITICAL`, `admin` בלבד, `ttl_seconds=600`, `allow_auto_approve=False`, `AuditLedgerSigner`).
- **No Legacy Edits:** `git diff --name-only app/` חייב להישאר ריק.
