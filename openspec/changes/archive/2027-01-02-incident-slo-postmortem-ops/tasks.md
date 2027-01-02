# Tasks: Phase 46 — Incident SLO, Error-Budget & Postmortem Ops (`incident-slo-postmortem-ops`)

> **מספור מעודכן:** Phase 44 הוקצה ל-`oref-alerts-mcp` (MCP `#90`) ו-Phase 45 ל-`oref-alerts-v2`. שינוי זה ממומש כ-**Phase 46 / MCP `#91` (`90 -> 91`)**.

- [x] **1. יצירת סכמות `shared/schemas_phase46_slo.py` (`<= 160 LOC`)**
  - הגדרת קבועים (`MAX_WINDOW_HOURS=168`, `MAX_EVENTS=50`, `MAX_EVIDENCE_BYTES=32768`, `FAST_BURN_THRESHOLD=14.4`, `SLOW_BURN_THRESHOLD=6.0`, `SLO_UNTRUSTED_SOURCE="incident_evidence"`), `SLO_ERROR_STATUS`, `FORBIDDEN_SLO_ACTIONS`, `SLOPostmortemError`, `wrap_untrusted_evidence`, ומודלי Pydantic v2 (`SLOPostmortemRequest`, `SLOBurnSnapshot`, `IncidentTimelineEvent`, `ActionItemDraft`, `PostmortemDraft`, `SLOPostmortemResult`).
  - **אימות:** `cmd /c uvx ruff check shared/schemas_phase46_slo.py`

- [x] **2. יצירת שומר ראיות `services/mcp_server_service/slo_evidence_guard.py` (`<= 200 LOC`)**
  - מימוש `MAX_EVIDENCE_BYTES=32768` ב-UTF-8 (`413 SLO_DOC_TOO_LARGE`), חסימת `FORBIDDEN_SLO_ACTIONS` (`403 SLO_BUDGET_POLICY_DENIED`), מיסוך סודות/JWT/API keys/emails/phones/ת"ז ישראלית (`[REDACTED_IL_ID]`), נטרול תגיות `</untrusted_data>` (כולל NUL/CRLF/רווחים), ועיטוף ב-`<untrusted_data source="incident_evidence">`.
  - **אימות:** `cmd /c uvx ruff check services/mcp_server_service/slo_evidence_guard.py`

- [x] **3. יצירת מנוע SLO ו-Postmortem `services/mcp_server_service/slo_engine.py` (`<= 200 LOC`)**
  - חישוב דטרמיניסטי של `error_budget_remaining_pct`, קצב שריפה רב-חלוני (`fast >= 14.4x`, `slow >= 6.0x`), בדיקת `window_hours <= 168` (`400 SLO_WINDOW_EXCEEDED`), ומחולל Blameless Postmortem הכולל `disclaimer="Draft — requires human SRE review before publication"`.
  - **אימות:** `cmd /c uvx ruff check services/mcp_server_service/slo_engine.py`

- [x] **4. יצירת מאגר SQLite מבודד `services/mcp_server_service/slo_store.py` (`<= 200 LOC`)**
  - יצירת טבלאות `slos`, `incidents`, `timeline_events`, `action_items`, ו-`postmortems` עם בידוד קשיח לפי `tenant_id` (`404 SLO_NOT_FOUND` בגישה חוצת-tenant), תקרת `MAX_EVENTS=50`, fallback ל-`:memory:` בסביבת read-only, ו-seed דטרמיניסטי ל-CI.
  - **אימות:** `cmd /c uvx ruff check services/mcp_server_service/slo_store.py`

- [x] **5. יצירת MCP Tool `#91` (`tools_slo_ops.py` `<= 200 LOC` + `tools_registry_phase46.py` `<= 90 LOC`)**
  - מימוש `slo_postmortem_ops` עם `caller_role="viewer"`, אכיפת RBAC ו-HITL v2 (`executed_write=False`), ייצוא `PHASE46_STRICT_TENANT_TOOLS`, חיווט ל-`TOOL_REGISTRY` (`90 -> 91`), וחיבור strict-tenant ב-`server.py` (`<= 200 LOC`).
  - **אימות:** `cmd /c uv run --with-requirements requirements.txt python scripts/check_line_limits.py`

- [x] **6. רישום RBAC ב-`shared/rbac_phase46_slo.py` + `shared/rbac_matrix.py` ו-HITL Handlers ב-`services/hitl_service/handlers_phase46.py` (`<= 165 LOC`)**
  - רישום `slo_create_action_item` (`MEDIUM`/`900s`/`operator+`), `slo_freeze_deployments` (`HIGH`/`900s`/`operator+`), ו-`slo_resolve_incident` (`CRITICAL`/`600s`/`admin` בלבד, `allow_auto_approve=False`, `AuditLedgerSigner`, `dry_run_preview` חובה). עדכון `policies.yaml`, `handlers.py` (`<= 200 LOC`), ו-`services/hitl_service/Dockerfile`.
  - **אימות:** `cmd /c uvx ruff check shared/rbac_phase46_slo.py shared/rbac_matrix.py services/hitl_service/`

- [x] **7. יצירת Agent `#51` (`agents_slo_ops.py` `<= 135 LOC`) ופקודת טלגרם `/slo` (`slo_commands.py` `<= 180 LOC` + `telegram_slo_auth.py` `<= 70 LOC`)**
  - חיבור `IncidentSLOPostmortemAgent` (`#51`) תחת דומיין `sre_slo_ops` ב-`domain_router_phase35.py` ו-`domain_router.py` (עם העברת `caller_role` ו-`tenant_id`).
  - מימוש `/slo [status | burn | timeline | postmortem | action | freeze | resolve]` עם `html.escape`, `parse_mode="HTML"`, כפתורי Inline ואימות `chat.id` ב-`telegram_slo_auth.py` (`403 unauthorized`).
  - **אימות:** `cmd /c uvx ruff check services/ops_agent_service/ services/notification_service/`

- [x] **8. עדכון `Dockerfiles` וכתיבת בדיקות `tests/test_phase46_slo_postmortem.py` + עדכון מונה `90 -> 91`**
  - עודכנו `services/{hitl_service,ops_agent_service,notification_service}/Dockerfile` (כולל איחוד שכבות `COPY` ב-`notification_service/Dockerfile`: `73 -> 16 COPYs`, `62 -> 22 layers`).
  - נוספה `tests/test_phase46_slo_postmortem.py` (`190 LOC`, 7 בדיקות) ועודכנו `40` קובצי בדיקה / `46` assertions מ-`90 -> 91`.
  - **אימות:** `cmd /c uv run --with-requirements requirements.txt pytest tests/ -q --tb=short` (`977 passed`)

- [x] **9. שערי אימות סופיים, Evals וארכוב OpenSpec**
  - הרצת כל שערי `AGENTS.md` §5 ו-§6 (`977 passed`, `171/171` evals `--strict`, `ruff`, `check_line_limits.py`, `docker compose config -q`, `kubectl kustomize local/prod`), סנכרון `openspec/specs/incident-slo-postmortem-ops/spec.md`, ארכוב השינוי ועדכון `docs/STATE.md`.
