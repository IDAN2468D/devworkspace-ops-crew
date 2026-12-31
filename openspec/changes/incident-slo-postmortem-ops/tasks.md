# Tasks: Phase 44 — Incident SLO, Error-Budget & Postmortem Ops (`incident-slo-postmortem-ops`)

> **Human Gate:** יש לאשר את `proposal.md`, `spec.md`, `design.md` ו-`tasks.md` לפני התחלת מימוש קוד. **אל תערוך קבצי קוד לפני אישור מפורש מהמשתמש**, וודא ש-PR `#109` (`fix/phase42-security-and-bugs`) מוזג ל-`main` לפני עריכת `services/mcp_server_service/server.py`.

- [ ] **1. יצירת סכמות `shared/schemas_phase44_slo.py` (`<= 155 LOC`)**
  - הגדרת קבועים (`MAX_WINDOW_HOURS=168`, `MAX_EVENTS=50`, `MAX_EVIDENCE_BYTES=32768`, `FAST_BURN_THRESHOLD=14.4`, `SLOW_BURN_THRESHOLD=6.0`, `SLO_UNTRUSTED_SOURCE="incident_evidence"`), `SLO_ERROR_STATUS`, `FORBIDDEN_SLO_ACTIONS`, `SLOPostmortemError`, `wrap_untrusted_evidence`, ומודלי Pydantic v2 (`SLOPostmortemRequest`, `SLOBurnSnapshot`, `IncidentTimelineEvent`, `ActionItemDraft`, `PostmortemDraft`, `SLOPostmortemResult`).
  - **אימות:** `uv run --with ruff ruff check shared/schemas_phase44_slo.py`

- [ ] **2. יצירת שומר ראיות `services/mcp_server_service/slo_evidence_guard.py` (`<= 165 LOC`)**
  - מימוש `MAX_EVIDENCE_BYTES=32768` ב-UTF-8 (`413 SLO_DOC_TOO_LARGE`), חסימת `FORBIDDEN_SLO_ACTIONS` (`403 SLO_BUDGET_POLICY_DENIED`), מיסוך סודות/JWT/API keys/emails/phones/ת"ז ישראלית (`[REDACTED_IL_ID]`), נטרול תגיות `</untrusted_data>` (כולל NUL/CRLF/רווחים), ועיטוף ב-`<untrusted_data source="incident_evidence">`.
  - **אימות:** `uv run --with ruff ruff check services/mcp_server_service/slo_evidence_guard.py`

- [ ] **3. יצירת מנוע SLO ו-Postmortem `services/mcp_server_service/slo_engine.py` (`<= 150 LOC`)**
  - חישוב דטרמיניסטי של `error_budget_remaining_pct`, קצב שריפה רב-חלוני (`fast >= 14.4x`, `slow >= 6.0x`), בדיקת `window_hours <= 168` (`400 SLO_WINDOW_EXCEEDED`), ומחולל Blameless Postmortem הכולל `disclaimer="Draft — requires human SRE review before publication"`.
  - **אימות:** `uv run --with ruff ruff check services/mcp_server_service/slo_engine.py`

- [ ] **4. יצירת מאגר SQLite מבודד `services/mcp_server_service/slo_store.py` (`<= 185 LOC`)**
  - יצירת טבלאות `slos`, `incidents`, `timeline_events`, `action_items`, ו-`postmortems` עם בידוד קשיח לפי `tenant_id` (`404 SLO_NOT_FOUND` בגישה חוצת-tenant), תקרת `MAX_EVENTS=50`, ו-seed דטרמיניסטי ל-CI.
  - **אימות:** `uv run --with ruff ruff check services/mcp_server_service/slo_store.py`

- [ ] **5. יצירת MCP Tool `#90` (`tools_slo_ops.py` `<= 175 LOC` + `tools_registry_phase44.py` `<= 75 LOC`)**
  - מימוש `slo_postmortem_ops` עם `caller_role="viewer"`, אכיפת RBAC ו-HITL v2 (`executed_write=False`), ייצוא `PHASE44_STRICT_TENANT_TOOLS`, חיווט ל-`TOOL_REGISTRY` (`89 -> 90`), וחיבור strict-tenant דרך helper/registry ללא חריגה מ-`200 LOC` ב-`server.py` (לאחר מיזוג PR `#109`).
  - **אימות:** `uv run python scripts/check_line_limits.py`

- [ ] **6. רישום RBAC ב-`shared/rbac_phase35.py` ו-HITL Handlers ב-`services/hitl_service/handlers_phase44.py` (`<= 160 LOC`)**
  - רישום `slo_create_action_item` (`MEDIUM`/`900s`/`operator+`), `slo_freeze_deployments` (`HIGH`/`900s`/`operator+`), ו-`slo_resolve_incident` (`CRITICAL`/`600s`/`admin` בלבד, `allow_auto_approve=False`, `AuditLedgerSigner`, `dry_run_preview` חובה). עדכון `policies.yaml` ו-`handlers.py` (`<= 200 LOC`).
  - **אימות:** `uv run --with ruff ruff check shared/rbac_phase35.py services/hitl_service/handlers_phase44.py services/hitl_service/handlers.py`

- [ ] **7. יצירת Agent `#51` (`agents_slo_ops.py` `<= 135 LOC`) ופקודת טלגרם `/slo` (`slo_commands.py` `<= 180 LOC` + `telegram_slo_auth.py` `<= 70 LOC`)**
  - חיבור `IncidentSLOPostmortemAgent` (`#51`) תחת דומיין `sre_slo_ops` ב-`domain_router_phase35.py` (עם העברת `caller_role` ו-`tenant_id`).
  - מימוש `/slo [status | burn | timeline | postmortem | action | freeze | resolve]` עם `html.escape`, `parse_mode="HTML"`, כפתורי Inline ואימות `chat.id` ב-`telegram_slo_auth.py` (`403 unauthorized`).
  - **אימות:** `uv run --with ruff ruff check services/ops_agent_service/ services/notification_service/`

- [ ] **8. עדכון `Dockerfiles` וכתיבת בדיקות `tests/test_phase44_slo_postmortem.py` + עדכון מונה `89 -> 90`**
  - וידוא שה-`Dockerfile` של `mcp_server_service`, `hitl_service`, `ops_agent_service` ו-`notification_service` מעתיקים את כל מודולי Phase 44.
  - כיסוי: burn-rate, `MAX_WINDOW_HOURS`, `MAX_EVIDENCE_BYTES` (`413`), `MAX_EVENTS` (`50`), PII/closing-tag injection, בידוד `tenant_id` (`404`), RBAC (`viewer`/`operator`/`admin`), `SLO_BUDGET_POLICY_DENIED` (`403`), HITL `MEDIUM`/`HIGH`/`CRITICAL`, Agent `#51`, Telegram `/slo` + callback auth, ועדכון בדיקות מונה `89 -> 90`.
  - **אימות:** `cmd /c uv run --with-requirements requirements.txt pytest tests/test_phase44_slo_postmortem.py -v`

- [ ] **9. שערי אימות סופיים, Evals וארכוב OpenSpec**
  - הרצת כל שערי `AGENTS.md` §5 ו-§6, סנכרון `openspec/specs/incident-slo-postmortem-ops/spec.md`, ארכוב השינוי ועדכון `docs/STATE.md`.
  - **אימות:**
    ```powershell
    openspec validate --all --strict
    cmd /c uv run python scripts/check_line_limits.py
    cmd /c uv run --with ruff ruff check .
    cmd /c uv run --with-requirements requirements.txt pytest tests/ -q
    cmd /c uv run --with-requirements requirements.txt python -m evals.runner --mode deterministic --strict
    cmd /c docker compose config -q
    git diff --name-only main -- app/
    ```
