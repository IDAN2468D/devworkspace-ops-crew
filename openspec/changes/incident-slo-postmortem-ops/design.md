# Design: Phase 44 — Incident SLO, Error-Budget & Postmortem Ops (`incident-slo-postmortem-ops`)

## ארכיטקטורה וזרימת נתונים
```mermaid
flowchart TD
    User["Telegram (/slo) / Free-text HE/EN"] --> Notif["notification-service (slo_commands.py + HTML escape + callback auth)"]
    Notif -->|"Read-Only (status / burn / timeline / postmortem, viewer+)"| Agent["ops-agent-service (Agent #51 IncidentSLOPostmortemAgent, domain=sre_slo_ops)"]
    Agent -->|"caller_role + tenant_id"| MCP["mcp-server-service (MCP #90 slo_postmortem_ops)"]
    MCP --> Guard["slo_evidence_guard.py (<=32KB UTF-8, PII/secret redact, untrusted_data)"]
    MCP --> Engine["slo_engine.py (burn rate 1h/5m >= 14.4x, 6h/30m >= 6.0x, window <= 168h)"]
    MCP --> Store["slo_store.py (SQLite tenant_id isolated, events <= 50, postmortem draft)"]
    Notif -->|"Write Proposal (action -> MEDIUM | freeze -> HIGH | resolve -> CRITICAL admin)"| HITL["hitl-service (handlers_phase44.py + AuditLedgerSigner + dry_run_preview)"]
    MCP -.->|"executed_write=False (proposal only)"| HITL
```

## מיפוי קבצים ומגבלת `<= 200 LOC`
כל מודול Python חדש או ערוך תחת `services/`, `shared/` ו-`evals/` חייב להישאר `<= 200 LOC` (נאכף ע"י `scripts/check_line_limits.py`):

| קובץ | סטטוס | אחריות | תקרת LOC |
|---|---|---|---|
| `shared/schemas_phase44_slo.py` | **חדש** | סכמות Pydantic v2 (`SLOPostmortemRequest`, `SLOBurnSnapshot`, `IncidentTimelineEvent`, `ActionItemDraft`, `PostmortemDraft`, `SLOPostmortemResult`), קבועי תקרה, `SLO_ERROR_STATUS`, `SLOPostmortemError`, `wrap_untrusted_evidence` | `<= 155` |
| `services/mcp_server_service/slo_evidence_guard.py` | **חדש** | אכיפת `MAX_EVIDENCE_BYTES=32768` ב-UTF-8 (`413 SLO_DOC_TOO_LARGE`), מיסוך סודות/JWT/PII ישראלי (`[REDACTED_IL_ID]`), חסימת `disable_alerting`/`wipe_timeline` (`403 SLO_BUDGET_POLICY_DENIED`), נטרול `</untrusted_data>` ועיטוף `<untrusted_data source="incident_evidence">` | `<= 165` |
| `services/mcp_server_service/slo_engine.py` | **חדש** | חישוב דטרמיניסטי של `error_budget_remaining_pct`, קצב שריפה רב-חלוני (`fast >= 14.4x`, `slow >= 6.0x`), אימות `window_hours <= 168` (`400 SLO_WINDOW_EXCEEDED`), ומחולל טיוטת Blameless Postmortem עם disclaimer קשיח | `<= 150` |
| `services/mcp_server_service/slo_store.py` | **חדש** | שכבת SQLite מקומית (`slos`, `incidents`, `timeline_events`, `action_items`, `postmortems`) עם בידוד קשיח לפי `tenant_id`, תקרת `MAX_EVENTS=50`, ו-seed דטרמיניסטי ל-CI | `<= 185` |
| `services/mcp_server_service/tools_slo_ops.py` | **חדש** | כלי MCP `#90` (`slo_postmortem_ops`) עם `caller_role="viewer"`, אכיפת RBAC ו-HITL v2 (`executed_write=False`), ייצוא `PHASE44_STRICT_TENANT_TOOLS` ו-`get_slo_store` | `<= 175` |
| `services/mcp_server_service/tools_registry_phase44.py` | **חדש** | רישום MCP `#90` ב-`TOOL_REGISTRY` (`89 -> 90`), `PHASE44_STRICT_TENANT_TOOLS`, `PHASE44_TOOL_SPECS`, `check_phase44_tool_role` + חיווט ב-`tools_registry.py` | `<= 75` |
| `services/hitl_service/handlers_phase44.py` | **חדש** | Handlers עבור `slo_create_action_item` (`MEDIUM`/`900s`/`operator+`), `slo_freeze_deployments` (`HIGH`/`900s`/`operator+`), `slo_resolve_incident` (`CRITICAL`/`600s`/`admin`, `allow_auto_approve=False`, `AuditLedgerSigner`, `dry_run_preview` חובה) + עדכון `policies.yaml` ו-`handlers.py` | `<= 160` |
| `services/ops_agent_service/agents_slo_ops.py` | **חדש** | סוכן `#51` (`IncidentSLOPostmortemAgent`), זיהוי כוונות HE/EN, הפעלת MCP `#90` עם `caller_role` ו-`tenant_id`, חיווט ב-`domain_router_phase35.py` | `<= 135` |
| `services/notification_service/services/slo_commands.py` | **חדש** | פקודת טלגרם `/slo [status \| burn \| timeline \| postmortem \| action \| freeze \| resolve]` עם `html.escape`, `parse_mode="HTML"`, בדיקת RBAC ואישור `chat.id` ב-callbacks | `<= 180` |
| `services/notification_service/routers/telegram_slo_auth.py` | **חדש (מומלץ)** | אימות `callback_query.message.chat.id` עבור `slo_*:` מבלי להרחיב את `telegram.py` (שכבר עומד על `196–199 LOC`) | `<= 70` |
| `tests/test_phase44_slo_postmortem.py` | **חדש** | בדיקות סכמות, burn-rate, `MAX_WINDOW_HOURS`/`MAX_EVIDENCE_BYTES`/`MAX_EVENTS`, PII/injection, בידוד `tenant_id`, RBAC/HITL, Agent `#51`, Telegram `/slo` ועדכון מונה `89 -> 90` | N/A |

## אילוצי קבצי תשתית ו-LOC Headroom
- **`services/mcp_server_service/server.py` (194 LOC ב-`main`, `200 LOC` ב-PR `#109`):** **אין לערוך במסגרת הצעה זו!** בזמן המימוש (לאחר מיזוג PR `#109`), יש לאגד את `STRICT_TENANT_TOOLS` ב-`tools_registry.py` או במודול עזר ייעודי כדי להימנע מחריגת `200 LOC` ב-`server.py`.
- **`services/ops_agent_service/domain_router.py` (200 LOC ב-`main`):** מצומצם ב-branch התחזוקה הנוכחי (`chore/phase44-openspec-and-hygiene`) ע"י הוצאת מילות מפתח/בונים ל-`domain_router_phase35.py` כך שיש מרחב נשימה להוספת `sre_slo_ops`.
- **`services/hitl_service/handlers.py` (191 LOC)** ו-**`services/notification_service/routers/telegram.py` (199 LOC):** בעת המימוש יש לחבר דרך מודול עזר (`telegram_slo_auth.py` / רישום מרוכז) ולא לנפח מעל `200 LOC`.
- **`shared/rbac_matrix.py` (194 LOC):** אין צורך להרחיבו — הרשאות Phase 44 יירשמו ב-`shared/rbac_phase35.py` (`61 LOC`) וב-`tools_registry_phase44.py`.
- **Dockerfiles:** יש לוודא שה-`Dockerfile` של `mcp_server_service`, `hitl_service`, `ops_agent_service` ו-`notification_service` מעתיקים את כל קבצי Phase 44 החדשים.

## עקרונות אבטחה ו-Zero-Trust
- **100% Free & Local:** SQLite מקומי ו-Mock דטרמיניסטי ל-CI, ללא תלויות SaaS בתשלום.
- **No Unapproved Mutations:** פעולות כתיבה (`propose_action_item`, `propose_freeze_deploys`, `propose_resolve_incident`) מחזירות הצעה בלבד (`executed_write=False`, `allow_auto_approve=False`).
- **Fail-Closed RBAC & Policy Guard:** ברירת מחדל `caller_role="viewer"`; חסימת `disable_alerting`/`wipe_timeline`/`override_error_budget`/`force_resolve` בקוד `403 SLO_BUDGET_POLICY_DENIED`.
- **Untrusted Evidence Isolation:** מיסוך PII/סודות + `MAX_EVIDENCE_BYTES=32768` (`413`) + `<untrusted_data source="incident_evidence">`.
- **Strict `tenant_id` Isolation:** כל שאילתה ו-HITL action מסוננים לפי `tenant_id`; כשלון או חציית דייר מחזירים `404 SLO_NOT_FOUND`.
- **No Legacy Edits:** `git diff --name-only app/` חייב להישאר ריק.

## הפניית חוזה JSON (`shared/schemas_phase44_slo.py`)
- **Constants:** `MAX_WINDOW_HOURS=168`, `MAX_EVENTS=50`, `MAX_EVIDENCE_BYTES=32768`, `FAST_BURN_THRESHOLD=14.4`, `SLOW_BURN_THRESHOLD=6.0`, `SLO_UNTRUSTED_SOURCE="incident_evidence"`.
- **HITL Actions:** `SLO_ACTION_ITEM="slo_create_action_item"` (`MEDIUM`, `ttl=900`, `operator+`), `SLO_FREEZE_DEPLOYS="slo_freeze_deployments"` (`HIGH`, `ttl=900`, `operator+`), `SLO_RESOLVE_INCIDENT="slo_resolve_incident"` (`CRITICAL`, `ttl=600`, `admin`-only).
- **Error Codes (`SLO_ERROR_STATUS`):** `SLO_INVALID_INPUT` (`400`), `SLO_WINDOW_EXCEEDED` (`400`), `SLO_DOC_TOO_LARGE` (`413`), `SLO_NOT_FOUND` (`404`), `SLO_BUDGET_POLICY_DENIED` (`403`), `FORBIDDEN` (`403`).
- **Action Literal:** `status`, `burn`, `timeline`, `draft_postmortem`, `propose_action_item`, `propose_freeze_deploys`, `propose_resolve_incident`.
- **Forbidden Actions:** `disable_alerting`, `wipe_timeline`, `override_error_budget`, `force_resolve`.
- **Models & Helpers:** `SLOPostmortemRequest`, `SLOBurnSnapshot`, `IncidentTimelineEvent`, `ActionItemDraft`, `PostmortemDraft`, `SLOPostmortemResult`, `SLOPostmortemError`, `wrap_untrusted_evidence`.
