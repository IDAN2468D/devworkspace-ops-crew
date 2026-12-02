# STATE — מצב פרויקט נוכחי (`devworkspace-ops-crew`)

- **ענף פעיל:** `feat/phase6-mongo-audit-replay`
- **תאריך עדכון אחרון:** `2026-12-02`
- **סטטוס כללי:** ✅ כל שלבי הפיתוח (שלב 0 עד שלב 6 + שלב 5.5 Unified MCP Gateway — 10 מיקרוסרוויסים + Unified MCP Gateway + `audit-service` + `MongoDB 7` Audit & Time-Travel Replay) הושלמו (11 תיקיות Postman / 53 בקשות, דשבורד Grafana מעודכן עם פאנלי MCP, כל הקבצים החדשים <=200 שורות).

## מיפוי שימושים בתיקיית `app/` (מונולית מורשת)
| קובץ תלוי | שימוש ב-`app/` | סטטוס |
| :--- | :--- | :--- |
| `Dockerfile` (שורש) | `uvicorn app.main:app` | מורשה — ייצור רץ מ-`services/*/Dockerfile` ב-`docker-compose.yml` וב-`infra/k8s/` |
| `tests/conftest.py` | Fixtures ל-`app.{auth,db,hitl,main,rag,tools}` | נשמר לתאימות לאחור (NFR) עם `USE_REAL_MCP=false` מבודד |
| `tests/test_api.py`, `tests/test_auth.py`, `tests/test_hitl.py`, `tests/test_rag.py` | בדיקות מונולית קיימות | עוברות 100% ללא שבירה |
| 17 קובצי בדיקות המיקרוסרוויסים (`tests/test_*.py`) | בדיקות `services/`, `shared/` ו-`evals/` | מקור האמת המרכזי |

## סטטוס שלבים
- [x] שלב 0: מסמכי ממשל (`AGENTS.md`, `PRD.md`, `SPEC.md`, `PLAN.md`, `STATE.md`) ומיפוי `app/`
- [x] שלב 1: Guardrails (`guardrails.py`), Context Engineering (`context_manager.py`), Telemetry (`telemetry.py`) ומדדי Prometheus
- [x] שלב 2: Custom MCP Server (`services/mcp_server_service/`), חיבור ל-Gateway/Compose/Prometheus ותיקייה 10 ב-Postman
- [x] שלב 3: Agents Evaluation (`evals/` — 30 תרחישים) + CI Evals Gate + אכיפת תקרת 200 שורות
- [x] שלב 4: ארכיטקטורת Kubernetes מלאה עם Kustomize (`infra/k8s/{base,overlays/local,overlays/prod,scripts}`), CD Workflow (`.github/workflows/cd.yml`) ו-`README.md`
- [x] שלב 5.1: SSE Streaming (`POST /api/v1/ops/run/stream` + `sse_proxy.py`), Semantic Cache (`semantic_cache.py`), Multi-Model Fallback (`model_router.py`) ו-Live Telegram Progress (`editMessageText`)
- [x] שלב 5.2: HITL v2 — Policy Engine (`policies.yaml`, `policy_engine.py`), `PATCH` Edit, `Idempotency-Key`, TTL Expiration (`hitl.action.expired`), Compensating Rollback (`rollback.py`, `hitl.action.undone`) ו-Tenant Isolation
- [x] שלב 5.3: Telegram Multimodal (`multimodal.py` — Voice-to-Ops & Screenshot-to-Issue), Reply-to-Edit ו-Event-Driven CI Self-Healing (`ci_healer.py` -> `ci.diagnosis.ready`)
- [x] שלב 5.4: RAG v2 (`sync_tracker.py` SHA-256 Incremental Sync + `reranker.py` Post-RRF Reranking & Citations) ו-Hybrid Evals (`llm_judge.py`, `history_store.py`, `--mode live --compare-baseline`, `.github/workflows/evals_nightly.yml`)
- [x] שלב 5.5: OpenTelemetry Tracing (`shared/tracing.py` בכל 9 השירותים + W3C `traceparent`), Grafana Provisioning (`infra/grafana/provisioning/`), Prometheus Alerts (`infra/prometheus/alert_rules.yml`), Tempo (`docker-compose.yml` + `infra/k8s/base/infra/tracing.yaml`) ו-Multi-Tenant RBAC (`shared/rbac.py`, JWT `role`/`tenant_id`, אכיפה ב-`api-gateway` וב-`mcp-server-service`)
- [x] שלב 5.6: אימות מקצה לקצה (`131 passed`, `30/30 evals`, תקרת <=200 שורות לכל הקבצים החדשים, `ruff`, `docker compose`, `kubectl kustomize`) ועדכון תיעוד
- [x] שלב 6.1: סכמות משותפות ב-`shared/schemas.py` (`AuditEventRecord`, `AgentRunTrace`, `AuditAnalyticsSummary`, `ReplayRequest`, `ReplayResult`), תשתית `mongodb:7` + `audit-service` ב-`docker-compose.yml` ו-`.env.example`
- [x] שלב 6.2: הקמת מיקרוסרוויס #10 `services/audit_service/` (`config.py`, `mongo_store.py` עם Motor + Aggregation Pipelines + `InMemoryAuditStore`, `replay.py` עם `dry_run`/`live` + Diff + `export_eval_jsonl`, `main.py` עם צרכן Kafka על `ALL_TOPICS` ו-Prometheus `/metrics` — כולם <=200 שורות)
- [x] שלב 6.3: ניתוב `/api/v1/audit/*` + אכיפת RBAC (`admin`/`developer`, `viewer -> 403`, Anti-Spoofing `X-Tenant-ID`) ב-`api-gateway`, ניטור ב-`infra/prometheus/prometheus.yml` ומניפסטים ב-`infra/k8s/base/{infra/mongodb.yaml,services/audit-service.yaml}`
- [x] שלב 6.4: בדיקות `tests/test_audit_service.py` (8 בדיקות, סה"כ `146 passed`), תיקייה 11 ב-Postman (`11 - ביקורת ושחזור ריצות (Audit & Replay)`), ועדכון `PRD.md`, `SPEC.md`, `PLAN.md`, `STATE.md`, `README.md`
- [x] תיקון Telegram Email & HITL: Fallback אוטומטי ל-`pending` עבור פעולות `HIGH` (כמו `gmail_send`) תחת `TELEGRAM_AUTO_EXECUTE=true` עם שליחת כרטיס `Approve/Reject` בטלגרם, והוספת ערוץ התראות מייל אוטומטי (`services/notification_service/email_channel.py` + פקודת `/email`) לפעולות מהטלגרם.
- [x] שלב 5.5 (Unified MCP Gateway & Protocol Upgrade): שדרוג `mcp-server-service` ל-Unified MCP Gateway עם MCP Prompts (`prompts/list`, `prompts/get`), Dynamic Resource Templates (`workspace://specs/{doc_id}`, `workspace://hitl/{action_id}`, `workspace://events/topic/{topic}`), 5 כלים חדשים (`invoke_ops_crew` עם הגנת רקורסיה `X-MCP-Origin`, `hitl_manage_action` עם `undo` ל-`admin` בלבד, `search_dlq_events`, `index_spec_document`, `run_evals_suite`), חיבור `ops-agent-service` דרך `UnifiedMCPClient` עם Fallback, מדדי Prometheus (`mcp_resource_reads_total`, `mcp_prompt_requests_total`, `caller` label) + פאנלי Grafana ב-`ops_crew_overview.json`, ו-6 בקשות Postman חדשות בתיקייה 10 (סה"כ 53 בקשות).
