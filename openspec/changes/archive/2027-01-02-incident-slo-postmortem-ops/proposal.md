# Proposal: Phase 46 — Incident SLO, Error-Budget & Postmortem Ops (`incident-slo-postmortem-ops`)

## למה השינוי נחוץ?
לאחר Phase 43 (`second-brain-graph-ops`), Phase 44 (`oref-alerts-mcp`, MCP `#90`) ו-Phase 45 (`oref-alerts-v2`), פלטפורמת `devworkspace-ops-crew` מריצה `90` כלי MCP ו-`50` סוכנים. למרות שכבר קיימים כלי ניטור תשתיות (`k8s_cluster_ops`, `IncidentSREAgent`, התראות Alertmanager ו-Grafana), עדיין חסרה יכולת מאוחדת ומבוקרת לניהול **SLO / Error-Budget Burn Rate**, בניית **ציר זמן מאוחד לאירועים (Incident Timeline)**, והפקת **טיוטת Blameless Postmortem דטרמיניסטית** עם מעקב אחר פריטי פעולה (`action_items`) והקפאת פריסות (`deploy freeze`) דרך שער HITL v2.

Phase 46 מוסיף את **MCP Tool `#91` (`slo_postmortem_ops`)**, **Agent `#51` (`IncidentSLOPostmortemAgent`, דומיין `sre_slo_ops`)**, ופקודת טלגרם **`/slo`** — ב-**100% חינם ולוקאלי** (SQLite מקומי + Mock דטרמיניסטי ל-CI, ללא PagerDuty / Datadog / Opsgenie / Incident.io בתשלום).

## מה כולל השינוי?
1. **מנוע SLO ו-Error-Budget מקומי (`slo_engine.py`):**
   - חישוב דטרמיניסטי של זמינות, `error_budget_remaining_pct`, וקצב שריפה (`burn_rate`) רב-חלוני (`fast`: `1h/5m >= 14.4x`, `slow`: `6h/30m >= 6.0x`).
   - תקרות קשיחות למניעת DoS: `MAX_WINDOW_HOURS = 168` (`7d`) ו-`MAX_EVENTS = 50`.
2. **שומר ראיות ו-PII (`slo_evidence_guard.py`):**
   - תקרת גודל ראיות `MAX_EVIDENCE_BYTES = 32768` bytes ב-UTF-8 (חריגה מחזירה `413 SLO_DOC_TOO_LARGE`).
   - מיסוך סודות/טוקנים/JWT/מפתחות API ו-PII ישראלי (`[REDACTED_IL_ID]`, כרטיסי אשראי, מיילים, טלפונים) לפני שמירה, לוגים, פלט LLM או טלגרם.
   - נטרול תגיות סגירה `</untrusted_data>` (כולל NUL, CRLF, רווחים ואותיות גדולות) ועיטוף טקסט לא מהימן ב-`<untrusted_data source="incident_evidence">`.
3. **מאגר SQLite מבודד לפי `tenant_id` (`slo_store.py`):**
   - טבלאות `slos`, `incidents`, `timeline_events`, `action_items`, ו-`postmortems` ב-SQLite מקומי (`data/slo_postmortem.sqlite3` / `SLO_POSTMORTEM_DB_PATH` / `:memory:`) עם בידוד קשיח לפי `tenant_id` (גישה חוצת-tenant מחזירה `404 SLO_NOT_FOUND`).
   - מחולל טיוטת Blameless Postmortem דטרמיניסטי עם הבהרה מפורשת שאינה מהווה דוח סופי לפני סקירת SRE אנושית (`executed_write=False`).
4. **שער HITL v2 ו-RBAC קפדני:**
   - פעולות קריאה (`status`, `burn`, `timeline`, `draft_postmortem`) פתוחות ל-`viewer+` ורצות כ-Read-Only (`executed_write=False`).
   - `propose_action_item` -> `slo_create_action_item` (`MEDIUM`, `ttl_seconds=900`, `allow_auto_approve=False`, `operator+`).
   - `propose_freeze_deploys` -> `slo_freeze_deployments` (`HIGH`, `ttl_seconds=900`, `allow_auto_approve=False`, `operator+`).
   - `propose_resolve_incident` -> `slo_resolve_incident` (`CRITICAL`, `ttl_seconds=600`, `allow_auto_approve=False`, `admin` בלבד, חתימת `AuditLedgerSigner` ו-`dry_run_preview` חובה).
5. **MCP `#91`, Agent `#51` ופקודת טלגרם `/slo`:**
   - רישום `slo_postmortem_ops` ב-`TOOL_REGISTRY` (`90 -> 91`) עם `PHASE46_STRICT_TENANT_TOOLS` ו-`caller_role="viewer"`.
   - רישום RBAC ייעודי ב-`shared/rbac_phase46_slo.py` וחיווט ב-`shared/rbac_matrix.py`.
   - הוספת `IncidentSLOPostmortemAgent` (`#51`) תחת דומיין `sre_slo_ops` ב-`domain_router_phase35.py`.
   - פקודת `/slo [status | burn | timeline | postmortem | action | freeze | resolve]` עם כרטיסי HTML מוגני XSS וכפתורי Inline.

## Non-Goals / Out of Scope
- **0 שינויים במונוליט `app/`** (`git diff --name-only app/` חייב להישאר ריק).
- **אין שימוש בשירותי Incident Management / Observability בתשלום** (ללא PagerDuty, Opsgenie, Datadog, Incident.io או APIs ענניים בתשלום) — 100% SQLite מקומי ו-Mock דטרמיניסטי ל-CI.
- **אין ביצוע Rollback, Restart או הקפאת פריסות אוטומטית** ללא מעבר ואישור מפורש דרך `HITL v2`.
- **אין שמירת ראיות לא ממוסכות או חסרות עטיפת `<untrusted_data source="incident_evidence">`** במסד הנתונים או בפלט.
- **אין עקיפה של מגבלת `200 LOC`**: כל מודול Python חדש או ערוך תחת `services/`, `shared/` ו-`evals/` חייב להישאר `<= 200 LOC`.
