# PLAN — תוכנית ביצוע מדורגת (שלב 5 — `devworkspace-ops-crew`)

כל פקודות הטרמינל מותאמות לסביבת Windows / Antigravity עם הקידומת `cmd /c`. ענף עבודה מומלץ: `feat/phase5-enterprise-ai-platform`

## שלב 5.1: Streaming (`SSE`), Semantic Cache ו-Model Fallback (ימים 1–3)

- [x] הוספת סכמות `SSEEvent` ו-`CacheMetadata` ב-`shared/schemas.py`.
- [x] יצירת `services/ops_agent_service/semantic_cache.py` (עד 200 שורות) — Cache סמנטי ב-`Redis` עם `in-memory fallback` לטסטים ומדדי `semantic_cache_hits_total`.
- [x] יצירת `services/ops_agent_service/model_router.py` (עד 200 שורות) — מנגנון Fallback בין מודלים עם Exponential Backoff ומדד `agent_model_fallbacks_total`.
- [x] יצירת `services/ops_agent_service/streaming.py` ו-`services/api_gateway/sse_proxy.py` (כל אחד עד 200 שורות) וחשיפת `POST /api/v1/ops/run/stream`.
- [x] שדרוג `services/notification_service/main.py` לתמיכה ב-Live Progress (`editMessageText` עם Throttling).
- [x] כתיבת `tests/test_streaming_and_resilience.py` ואימות `pytest`.

## שלב 5.2: HITL v2 — Policy Engine, Edit, TTL, Idempotency ו-Undo (ימים 4–5)

- [x] יצירת `services/hitl_service/policies.yaml` ו-`services/hitl_service/policy_engine.py` (עד 200 שורות) לסיווג `LOW`/`MEDIUM`/`HIGH`.
- [x] יצירת `services/hitl_service/rollback.py` (עד 200 שורות) למימוש פעולות פיצוי (`gmail_draft`, `calendar_event_create`).
- [x] עדכון `services/hitl_service/db.py` ו-`main.py` להוספת `PATCH /api/v1/hitl/{action_id}`, `POST /api/v1/hitl/{action_id}/undo`, תמיכה ב-`Idempotency-Key` ושדה `expires_at` + פרסום `hitl.action.expired`.
- [x] חיבור Reply-to-Edit בטלגרם (`notification-service`) וייבוא בקשות חדשות לתיקיית `04 - HITL` ב-Postman.
- [x] כתיבת `tests/test_hitl_v2.py` (בדיקת חסימת `HIGH` מ-`auto_approve`, עריכה, פקיעה, אידמפוטנטיות ו-Undo).

## שלב 5.3: Telegram Multimodal ו-Event-Driven CI Self-Healing (ימים 6–8)

- [x] יצירת `services/notification_service/multimodal.py` (עד 200 שורות) לטיפול ב-`message.voice` (תמלול Audio) וב-`message.photo` (אבחון צילומי מסך + הפקדת `github_issue`).
- [x] יצירת `services/ops_agent_service/ci_healer.py` (עד 200 שורות) — צרכן Kafka על `webhook.github.received` המבצע אבחון שורש תקלה מול `PR Diff` ו-`SPEC` ומפרסם `ci.diagnosis.ready`.
- [x] חיבור `notification-service` ל-`ci.diagnosis.ready` לשליחת תקציר כשל CI + כפתורי אישור בטלגרם.
- [x] כתיבת `tests/test_multimodal_and_ci_healer.py` (במצב `dry_run` מבודד ללא קריאות חיצוניות).

## שלב 5.4: RAG v2 (`Reranking` + `Incremental Sync`) ו-Hybrid Evals (`LLM-as-a-Judge`) (ימים 9–10)

- [x] יצירת `services/rag_service/sync_tracker.py` (עד 200 שורות) למעקב `SHA-256` ומניעת אינדוקס כפול.
- [x] יצירת `services/search_service/reranker.py` (עד 200 שורות) לדירוג מחדש אחרי `RRF` והחזרת אובייקטי `Citation`.
- [x] יצירת `evals/llm_judge.py` ו-`evals/history_store.py` (עד 200 שורות כל אחד) ועדכון `evals/runner.py` לתמיכה ב-`--mode live` ו-`--compare-baseline`.
- [x] יצירת `.github/workflows/evals_nightly.yml` להרצת Hybrid Evals מתוזמנת ושמירת דוחות Regression כ-Artifact.
- [x] כתיבת `tests/test_rag_v2_and_evals_live.py`.

## שלב 5.5: OpenTelemetry Distributed Tracing, Grafana Provisioning ו-Multi-Tenant RBAC (ימים 11–13)

- [x] יצירת `shared/tracing.py` (עד 200 שורות) וחיבור `init_tracing` בכל 9 השירותים כולל שרשור `traceparent` ב-`httpx` וב-`Kafka`.
- [x] יצירת `infra/grafana/provisioning/` (`datasources.yml`, `dashboards.yml`, `ops_crew_overview.json`) ו-`infra/prometheus/alert_rules.yml`.
- [x] הוספת שירות `tempo` (או `jaeger`) ל-`docker-compose.yml` ול-`infra/k8s/base/infra/tracing.yaml`.
- [x] יצירת `shared/rbac.py` (עד 200 שורות), הרחבת JWT ב-`auth-service` (`role`, `tenant_id`), אכיפה ב-`api-gateway` וב-`mcp-server-service`, ובידוד `tenant_id` ב-`hitl_db`, `scheduler_db`, `ChromaDB` ו-`Elasticsearch`.
- [x] כתיבת `tests/test_tracing_and_rbac.py`.

## שלב 5.6: אימות מקצה לקצה, תיעוד ועדכון `STATE.md` (יום 14)

- [x] הרצת חבילת האימות המלאה (Windows / CI):

```bash
cmd /c uvx ruff check .
cmd /c uv run --with-requirements requirements.txt pytest tests/ -v
cmd /c uv run --with-requirements requirements.txt python -m evals.runner --mode deterministic --strict
cmd /c docker compose config -q
```

- [x] אימות שכל קובץ Python חדש תחת `services/`, `shared/` ו-`evals/` עומד בתקרת 200 השורות.
- [x] אימות מניפסטים מעודכנים של `infra/k8s/` (`kustomize build` / `kubeconform`).
- [x] עדכון `README.md`, `STATE.md` ו-Postman Collection לגרסת שלב 5.

---

# PLAN — תוכנית ביצוע מדורגת: `audit-service` + MongoDB (שלב 6)

ענף עבודה מומלץ: `feat/phase6-mongo-audit-replay`

## שלב 6.1: סכמות משותפות ותשתית MongoDB (יום 1)
- [x] הוספת מודלי Pydantic (`AuditEventRecord`, `AgentRunTrace`, `AuditAnalyticsSummary`, `ReplayRequest`, `ReplayResult`) ב-`shared/schemas.py`.
- [x] הוספת שירות `mongodb:7` (פורט `27017`, Volume מתמיד ו-Healthcheck) ו-`audit-service` (פורט `8009`) ל-`docker-compose.yml`.
- [x] עדכון `.env.example` עם `MONGO_URI`, `MONGO_DB_NAME` ו-`AUDIT_SERVICE_URL`.

## שלב 6.2: הקמת מיקרוסרוויס `audit-service` (ימים 2–3)
- [x] יצירת `services/audit_service/Dockerfile`, `requirements.txt` ו-`config.py` (עד 200 שורות).
- [x] יצירת `services/audit_service/mongo_store.py` (עד 200 שורות) — מימוש `AuditMongoStore` (Motor + אינדקסים + Aggregation Pipelines) ו-`InMemoryAuditStore` (Fallback לטסטים).
- [x] יצירת `services/audit_service/replay.py` (עד 200 שורות) — לוגיקת Time-Travel Replay (`dry_run` ו-`live`), חישוב Diff, והמרה ל-Eval JSONL.
- [x] יצירת `services/audit_service/main.py` (עד 200 שורות) — צרכן Kafka פאסיבי על `ALL_TOPICS`, חשיפת כל ה-Endpoints, וחיבור `shared/observability.py`, `shared/errors.py` ו-`shared/tracing.py`.

## שלב 6.3: חיבור ל-API Gateway, RBAC ו-Observability (יום 4)
- [x] עדכון `services/api_gateway/main.py` לניתוב `/api/v1/audit/*` אל `audit-service` עם אכיפת `RBAC` (`admin` ו-`developer` בלבד) והזרקת `tenant_id` מה-JWT.
- [x] הוספת `audit-service:8009` ל-`infra/prometheus/prometheus.yml` ולבדיקת ה-Aggregated Health ב-`api-gateway`.
- [x] יצירת מניפסטים של Kubernetes: `infra/k8s/base/infra/mongodb.yaml` ו-`infra/k8s/base/services/audit-service.yaml`, ועדכון `infra/k8s/base/kustomization.yaml` ו-`configmap.yaml`.

## שלב 6.4: בדיקות אוטומטיות, Postman ואימות מלא (יום 5)
- [x] כתיבת `tests/test_audit_service.py` המכסה קליטת אירועי Kafka, בידוד `tenant_id`, אכיפת RBAC (`viewer -> 403`), דוח Aggregation, Replay (`dry_run` + `live`) וייצוא Eval JSONL.
- [x] הוספת תיקייה `11 - ביקורת ושחזור ריצות (Audit & Replay)` לאוסף ה-Postman.
- [x] אימות תקרת 200 שורות לכל הקבצים החדשים תחת `services/audit_service/`.
- [x] הרצת חבילת האימות המחייבת (`AGENTS.md`) ועדכון `STATE.md` ו-`README.md`.

---

# PLAN — תוכנית ביצוע מדורגת: Unified MCP Gateway (שלב 5.5)

## שלב 5.5.1: ארגון מחדש של `mcp-server-service` והוספת Prompts + Dynamic Resources
- [x] יצירת `services/mcp_server_service/prompts.py` (<150 שורות) עם 3 תבניות הפרומפטים (`spec_compliance_review`, `incident_triage`, `morning_ops_brief`).
- [x] יצירת `services/mcp_server_service/resources.py` (<180 שורות) עם 3 משאבים סטטיים + 3 תבניות דינמיות (`specs/{doc_id}`, `hitl/{action_id}`, `events/topic/{topic}`).
- [x] עדכון `services/mcp_server_service/server.py` לתמיכה ב-`prompts/list`, `prompts/get`, `resources/templates/list`, `resources/read` דינמי, `/api/v1/mcp-server/prompts` ומדדי Prometheus החדשים.
- [x] עדכון `shared/rbac.py` עם `check_mcp_resource_permission(role, uri)` וטסטים ב-`tests/test_mcp_protocol_v2.py`.

## שלב 5.5.2: מימוש 5 הכלים החדשים ואיחוד `TOOL_REGISTRY`
- [x] יצירת `services/mcp_server_service/tools_ops.py` (`invoke_ops_crew`, `hitl_manage_action`, `search_dlq_events`) ו-`tools_dev.py` (`index_spec_document`, `run_evals_suite`).
- [x] יצירת `services/mcp_server_service/tools_registry.py` המאחד את 6 הכלים הקיימים + 5 החדשים, וכתיבת `tests/test_mcp_new_tools.py`.

## שלב 5.5.3: חיבור `ops-agent-service` ל-Unified MCP Gateway
- [x] הוספת `use_unified_mcp_gateway` ב-`services/ops_agent_service/config.py`, מימוש `UnifiedMCPClient`, ניתוב `search_hybrid_specs` ו-`index_doc_to_rag` עם Fallback, והגנת רקורסיה `X-MCP-Origin` ב-`main.py`.
- [x] כתיבת טסט אינטגרציה `tests/test_ops_unified_mcp.py`.

## שלב 5.5.4: תיעוד, Postman, Grafana ואימות סופי
- [x] הוספת 6 בקשות חדשות בעברית לתיקיית `10 - שרת MCP עצמאי (Custom MCP Server)` ב-Postman (`prompts/list`, `prompts/get`, `resources/templates/list`, `resources/read`, `hitl_manage_action`, `search_dlq_events`).
- [x] עדכון דשבורד Grafana (`infra/grafana/provisioning/dashboards/ops_crew_overview.json`) עם פאנלים ל-`mcp_tool_latency_seconds` (לפי `caller`), `mcp_resource_reads_total` ו-`mcp_prompt_requests_total`.
- [x] עדכון `PRD.md`, `SPEC.md`, `PLAN.md`, `STATE.md` ו-`README.md` והרצת חבילת האימות המלאה (`AGENTS.md`).

---

# PLAN — תוכנית ביצוע שדרוג v2.0 (Phases 1–5)

## Phase 1: ניקוי חוב טכני, מודולריות ומיגרציות Alembic
- [x] **1.1 ביקורת תיקיית `app/`:** בוצע `git grep` על `services/` (0 הפניות) ו-`tests/` (10 הפניות ב-`conftest.py`, `test_auth.py`, `test_hitl.py`, `test_rag.py`). בהתאם לכלל 4 ב-`AGENTS.md`, `app/` נשמרה לתאימות לאחור של 4 בדיקות המורשת.
- [x] **1.2 פירוק `services/notification_service/main.py`:** פוצל ל-`routers/{alerts,telegram,slack}.py` ול-`services/{dispatcher,command_router,telegram_client,telegram_commands}.py` עם `main.py` רזה (`102` שורות).
- [x] **1.3 פירוק `ops_agent_service/tools.py`, `scheduler_service` ו-`hitl_service`:** פיצול `tools/` לדומיינים (`registry`, `github`, `workspace`, `infra`), הפרדת Routers/Services ב-`scheduler_service` והפרדת Routers/Executors ב-`hitl_service`.
- [x] **1.4 הטמעת Alembic:** אתחול Alembic ומיגרציות (`001_initial_schema`, ו-`002_hitl_v2_fields` ב-`hitl_service`) ב-`auth_service`, `hitl_service` ו-`scheduler_service`, שילוב ב-Dockerfiles וב-`initContainers` של Kubernetes.

## Phase 2: שדרוג ליבת ה-RAG וה-Semantic Cache
- [x] **2.1 Dynamic Cache Invalidation:** פרסום `rag.documents.updated` מ-`rag_service`, שמירת `cache:doc_deps:{doc_id}` ב-Redis וניקוי אוטומטי ב-`PIPELINE` ב-`ops_agent_service/semantic_cache.py` + מדד `semantic_cache_invalidations_total`.
- [x] **2.2 Parent-Child Chunking:** יצירת `services/rag_service/chunker.py` (Markdown H1–H3 + Python AST) ושדרוג `store.py` לשליפת Parent מלא לפי Child ללא כפילויות.
- [x] **2.3 Query Rewriting ו-CRAG:** יצירת `services/search_service/query_rewriter.py`, הוספת ספי `0.72`/`0.40` ו-`fallback_recommended` ב-`reranker.py`, וחיבור CRAG Fallback לכלי MCP ב-`ops_agent_service/agents.py`.

## Phase 3: אבטחת סוכנים, חוסן מודלים ושדרוג HITL v2
- [x] **3.1 Indirect Prompt Injection & Tool RBAC:** עטיפת קלטים חיצוניים ב-`<untrusted_data>` ב-`webhooks.py`, `guardrails.py` ו-`context_manager.py`; אכיפת `check_tool_rbac` (`shared/rbac.py`) ואימות Pydantic ב-`ops_agent_service/tools/`.
- [x] **3.2 Circuit Breaker ודחיסת הקשר:** הוספת Circuit Breaker (`3` כשלים/`60s` → `120s` cooldown) וניתוב מורכבות ב-`model_router.py`, ודחיסת פלטי כלים `>2000` טוקנים ב-`context_manager.py`.
- [x] **3.3 שדרוג `hitl_service`:** רמות סיכון `LOW`–`CRITICAL`, TTL `1800s`, Learned Preferences `auto_approve`, `dry_run_preview` בכרטיסי Telegram/Slack, אילוץ `UNIQUE (tenant_id, idempotency_key)`, ו-`verify_rollback_ready`.

## Phase 4: לולאת Evals סגורה, Counterfactual Replay ו-CI Gate
- [x] **4.1 Counterfactual Replay:** יצירת `services/audit_service/counterfactual.py` וחשיפת `POST /audit/replay/compare` (ו-`/api/v1/audit/replay/compare`) המחובר ל-`evals/llm_judge.py`.
- [x] **4.2 ייצוא כשלים לדאטאסט:** סימון אוטומטי (`eval_candidate: true`) ב-`audit_service/mongo_store.py` לריצות שנדחו ב-HITL או נחסמו ב-Guardrails + ייצוא JSONL ישיר ואידמפוטנטי אל `evals/datasets/`.
- [x] **4.3 CI Quality Gate:** הוספת `--smoke` ו-`--min-pass-rate 0.85` ב-`evals/runner.py` ו-Job `pr-smoke-evals` ב-`.github/workflows/ci.yml`.

## Phase 5: מניעת הצפת התראות, סטרימינג קולי ו-AI Observability
- [x] **5.1 Notification Debouncing:** מימוש `NotificationDebouncer` מבוסס Redis (`60s` עם `in-memory fallback`) ב-`services/notification_service/{debouncer,channels}.py`.
- [x] **5.2 סטרימינג קולי ואווטאר:** חיבור `sse_proxy.py` (`SentenceStreamBuffer`, `event: sentence`) אל `voice_reply.py` ו-`simli_avatar.py`.
- [x] **5.3 End-to-End Tracing ודשבורד AI:** הזרקת/חילוץ `traceparent` ב-`shared/events.py` (Kafka) וב-`ops_agent_service/mcp_client.py` (HTTP + JSON-RPC `meta`), ועדכון `ops_crew_overview.json` ו-`alert_rules.yml` במדדי TTFT p95, Cache `hit_ratio`, Token Cost, DLQ ו-HITL Rejection Rate.
- [x] **אימות סופי v2.0:** `ruff check .` PASS, `pytest tests/ -v` (**191 passed**), `evals.runner` deterministic (30/30) & smoke (15/15) PASS, `docker compose config -q` PASS, עדכון `PRD.md`, `SPEC.md`, `PLAN.md`, `STATE.md` ו-Postman.

---

# PLAN — תוכנית ביצוע שלב 7: Autonomous Engineering & Ops Platform

ענף עבודה: `feat/phase7-autonomous-ops-platform` (פירוט מלא: [PLAN_PHASE7.md](PLAN_PHASE7.md))

## שלב 7.1: `IncidentSREAgent`, Operator Mode, `Learned Memory` ו-`Output Budgeting`
- [x] יצירת `shared/schemas_phase7.py` (`<=180` LOC) ועדכון `shared/events.py` ב-5 נושאי Kafka חדשים (`ALL_TOPICS` = 18).
- [x] יצירת `services/ops_agent_service/{output_budget,learned_memory,agents_sre}.py`, עדכון `agents.py` (`route`/`tasks`) ו-`main.py` (`GET /api/v1/ops/learnings`).
- [x] יצירת `services/mcp_server_service/tools_sre.py`, `services/scheduler_service/operator_jobs.py` ו-Webhook ל-Alertmanager ב-`services/api_gateway/webhooks.py`.
- [x] כתיבת בדיקות `tests/test_phase7_sre_and_memory.py` ואימות מלא.

## שלב 7.2: צמד אבטחה (`AppSecTriageAgent` + `FalsifierAgent`), `Durable Execution` ומדיניות HITL
- [x] יצירת `services/mcp_server_service/tools_security.py` (`scan_dependencies_osv`, `check_ingress_reachability`, `verify_spec_drift`).
- [x] יצירת `services/ops_agent_service/{agents_security,durable_runner}.py` (`DBOS Transact` + `InMemoryDurableRunner`).
- [x] עדכון `services/hitl_service/{policies.yaml,handlers_phase7.py,handlers.py}` ו-`shared/rbac.py` עבור 6 פעולות HITL ו-6 כלי MCP חדשים.
- [x] כתיבת בדיקות `tests/test_phase7_security_and_durable.py` ואימות מלא.

## שלב 7.3: `FinOpsTokenGuardian`, `SpecDriftAndDocsAgent`, `ReleaseCaptain`, `MeetingIntel`, `Knowledge Graph` ו-5 Proactive Workflows
- [x] יצירת `services/ops_agent_service/{knowledge_graph,agents_governance}.py`, חשיפת `GET /api/v1/ops/graph/neighbors` ורישום כלל 7 סוכני שלב 7 ב-`agents.py`.
- [x] הרחבת `services/scheduler_service/{operator_jobs,operator_handlers}.py` לכל 5 המשימות הפרואקטיביות (`operator_sweep_15m`, `pre_meeting_dossier`, `weekly_dlq_postmortem`, `daily_cve_sweep`, `post_deploy_canary`).
- [x] רישום 6 כלי ה-MCP החדשים ב-`services/mcp_server_service/tools_registry.py` (17 כלים סה"כ).
- [x] כתיבת בדיקות `tests/test_phase7_finops_drift_graph.py` ואימות מלא.

## שלב 7.4: פרוטוקול `A2A v1.0.1`, Observability, Postman, Evals (40) ואימות סופי
- [x] יצירת `services/api_gateway/a2a_router.py` (`/.well-known/agent-card.json` חתום JWS, `POST/GET /api/v1/a2a/tasks`, SSE ומיפוי HITL ל-`input-required`).
- [x] עדכון `ops_crew_overview.json` (פאנלים 15–20), `alert_rules.yml`, `configmap.yaml`, `.env.example` ו-`docker-compose.yml`.
- [x] הוספת תיקייה `12 - סוכנים אוטונומיים ו-A2A (Phase 7)` ל-Postman והרחבת `evals/datasets/` ל-40 תרחישים דטרמיניסטיים.
- [x] עדכון `PRD.md`, `SPEC.md`, `PLAN.md`, `STATE.md`, `README.md`, כתיבת `tests/test_phase7_a2a_and_release.py` והרצת חבילת האימות המחייבת (`AGENTS.md`).

---

# PLAN — תוכנית ביצוע שלב 8: Personal, Business & Lifestyle Ops + WhatsApp Cloud API

ענף עבודה: `feat/phase8-personal-business-lifeops` (מדיניות Spec-First, תקרת `<=200` שורות לכל מודול Python חדש, אפס שינויים ב-`app/`, ו-`In-Memory Fallback` מלא).

## שלב 8.1: תשתית Life-Ops, ידע אישי ותדריך בוקר
- [x] יצירת `shared/schemas_phase8.py` ועדכון `shared/events.py` עם 4 נושאי Kafka חדשים (`lifeops.brief.ready`, `finance.receipt.flagged`, `crm.followup.due`, `commute.alert.ready`).
- [x] עדכון `ops_agent_service/config.py`, `notification_service/config.py` ו-`.env.example` למשתני 18 שרתי ה-MCP וערוץ `WhatsApp Cloud API`.
- [x] יצירת `mcp_connectors_lifeops.py`, `agents_personal.py` ו-`scheduler_service/lifeops_jobs.py` + בדיקות `tests/test_phase8_personal_lifeops.py`.

## שלב 8.2: ערוץ WhatsApp Cloud API, כספים, CRM ומחקר שוק
- [x] יצירת `notification_service/services/whatsapp_client.py` ו-`routers/whatsapp.py` (`GET hub.challenge`, `POST` עם אימות `X-Hub-Signature-256`, כפתורי `HITL v2` ו-Templates מחוץ לחלון 24 שעות) וחשיפת `/api/v1/webhooks/whatsapp` ב-`api_gateway/webhooks.py`.
- [x] הרחבת `mcp_connectors_lifeops.py`, יצירת `agents_business.py`, `hitl_service/handlers_phase8.py` ועדכון `policies.yaml` (16 מדיניות `LOW`–`CRITICAL`).
- [x] יצירת `mcp_server_service/tools_lifeops.py` ורישום 4 כלי ה-Gateway (`morning_brief_digest`, `receipt_audit_summary`, `lead_followup_scan`, `commute_weather_check` — 21 כלים סה"כ) + בדיקות `tests/test_phase8_business_and_hitl.py` ו-`tests/test_phase8_whatsapp_channel.py`.

## שלב 8.3: עיצוב, מכירות וגשר אוטומציות (`Canva`, `HubSpot`, `Airtable`, `Zapier/Make`)
- [x] יצירת `mcp_connectors_lifestyle.py` ו-`agents_creative_sales.py` (`CreativeAndBrandStudioAgent`, `SalesAndPipelineAgent`, `WorkflowBridgeAgent`) + בדיקות `tests/test_phase8_creative_and_sales.py`.

## שלב 8.4: ניווט, מזג אוויר, חופשות, מוזיקה ובית חכם
- [x] השלמת `Home Assistant`, `Google Maps`, `Airbnb`, `Weather` ו-`Spotify` MCPs, יצירת `agents_lifestyle.py` (`LocalConciergeAndCommuteAgent`, `VacationAndStayPlannerAgent`, `FocusAndMoodEnvironmentAgent`) והשלמת `SmartHomeRoutineAgent` + בדיקות `tests/test_phase8_lifestyle_and_smarthome.py`.

## שלב 8.5: Evals (55), Postman (תיקייה 13), תיעוד ואימות סופי
- [x] הרחבת `evals/datasets/` ב-15 תרחישי Evals דטרמיניסטיים חדשים (**55 תרחישים סה"כ**, `100%` מעבר ב-`--strict`).
- [x] הוספת תיקייה `13 - Life-Ops וערוץ WhatsApp (Phase 8)` לאוסף ה-Postman (`66` בקשות סה"כ, כולל `GET/POST /api/v1/webhooks/whatsapp` וכלי Life-Ops).
- [x] עדכון `PRD.md`, `SPEC.md`, `PLAN.md`, `STATE.md` ו-`README.md`, אימות תקרת `<=200` שורות והרצת חבילת האימות המחייבת (`AGENTS.md`).

## שלב 8.6: שדרוג Weather MCP ל-Tomorrow.io MCP App (Weather Intelligence)
- [x] עדכון `services/ops_agent_service/config.py`, `mcp_connectors_lifestyle.py` (9 כלי `WEATHER_READ_TOOLS` ב-`streamable-http` + Fallback ל-`stdio`) ו-`.env.example`.
- [x] עדכון הנחיות `LocalConciergeAndCommuteAgent`, `VacationAndStayPlannerAgent`, `DailyBriefingAgent` ו-`FastOpsAgent` להמרת קואורדינטות (`units="metric"`), ברירת מחדל ראשון לציון והתראות פעולה בעברית.
- [x] יצירת `services/mcp_server_service/weather_client.py` (`<=80` LOC) וחיבורו ב-`tools_lifeops.py` וב-`scheduler_service/lifeops_jobs.py` (כש-`use_mock=False`) עם Fallback שקט ל-Mock.
- [x] יצירת `services/notification_service/services/weather_command.py` (`<=60` LOC) וחיבור ניתוב `/weather` ועזרה ב-`command_router.py`.
- [x] עדכון `tests/test_phase8_personal_lifeops.py`, יצירת `tests/test_tomorrow_io_weather.py`, עדכון `STATE.md` והרצת חבילת האימות המחייבת (`AGENTS.md`).

---

# PLAN — תוכנית ביצוע שלב 9: Finance Intelligence & Autonomous Platform

ענף עבודה: `feat/phase9-finance-markets-autonomous-platform` (מדיניות Spec-First, תקרת `<=200` שורות לכל מודול Python חדש, אפס שינויים ב-`app/`, ו-`In-Memory Fallback` מלא).

## שלב 9.1: תשתית סכמות, נושאי Kafka (26) ומחברי Finance MCP (26)
- [x] יצירת `shared/schemas_phase9.py` ועדכון `shared/events.py` עם 4 נושאי Kafka חדשים (`ALL_TOPICS` = `26`).
- [x] יצירת `services/ops_agent_service/mcp_connectors_finance.py` (`Tiingo MCP` + `Coupler.io MCP` Read-Only עם Redis Cache `300s`) וחיבור ל-`mcp_connectors.py`.
- [x] יצירת `services/mcp_server_service/tools_finance.py` (`get_market_snapshot`, `get_fx_rate_ils`, `analyze_cashflow_variance`) ורישום ב-`tools_registry.py` (`24` כלי MCP סה"כ) + `tests/test_phase9_finance_mcp.py`.

## שלב 9.2: סוכני שוק ותזרים (29 סה"כ) + עבודות Cron פיננסיות
- [x] יצירת `services/ops_agent_service/agents_finance_markets.py` (`MarketAndPortfolioWatcherAgent`, `ExpenseAndCashflowAnalystAgent`) ורישום ב-`agents.py` וב-`shared/rbac.py`.
- [x] יצירת `services/scheduler_service/phase9_jobs.py` (`market_watch_30m`, `weekly_cashflow_audit`, `morning_voice_briefing_0730`), עדכון `services/hitl_service/policies.yaml` ויצירת `handlers_phase9.py` + `tests/test_phase9_finance_agents.py`.

## שלב 9.3: Self-Improving HITL Loop ו-Event-Driven Kafka Swarms
- [x] יצירת `services/audit_service/hitl_feedback.py` וחיבור `learned_memory.py` להצעת `save_learning` (`MEDIUM` HITL, ללא כתיבה אוטומטית).
- [x] יצירת `services/ops_agent_service/event_swarm_router.py` עם Debounce של `60s` ועטיפת `<untrusted_data>` + `tests/test_phase9_self_improving_and_swarms.py`.

## שלב 9.4: Voice-First Daily Briefing ו-24/7 Mobile Ops Control
- [x] יצירת `services/notification_service/services/voice_briefing.py` (תדריך בוקר קולי + Voice HITL Guardrail ל-`HIGH`/`CRITICAL`).
- [x] יצירת `services/notification_service/services/ops_commands.py` (`/ops status|cost|market|restart`) וחיבור ב-`command_router.py` עם `admin` RBAC, Allowlist שירותים ו-`CRITICAL` HITL + `tests/test_phase9_voice_and_mobile_ops.py`.

## שלב 9.5: Observability, Config, Postman Folder 14, 67 Evals ואימות סופי
- [x] עדכון `.env.example`, `docker-compose.yml` ו-`infra/k8s/base/configmap.yaml` עם 9 משתני הסביבה של שלב 9.
- [x] הוספת פאנלים 21–24 ב-`ops_crew_overview.json` ו-4 כללי התראה ב-`alert_rules.yml`.
- [x] הוספת תיקייה `14 - Finance, Markets & Autonomous Platform (Phase 9)` ל-Postman (`72` בקשות סה"כ).
- [x] הרחבת `evals/datasets/` ב-10 תרחישים דטרמיניסטיים חדשים (**67/67** ב-`--strict`) ועדכון `STATE.md`, `PRD.md`, `SPEC.md`, `PLAN.md` ו-`README.md`.

---

# PLAN — תוכנית ביצוע שלב 10: Enterprise Hardening, Verified Autonomy & Intelligence Upgrade

ענף עבודה: `feat/phase10-hardening-verified-autonomy` (אכיפת `<=200` שורות לכל קובץ Python תחת `services/`, `shared/`, `evals/` עם שער CI, אפס שינויים ב-`app/`, ו-`In-Memory Fallback` מלא).

## שלב 10.0: פיצול 24 קבצים חורגים ושער CI (`<= 200 LOC`)
- [x] יצירת `scripts/check_line_limits.py` וחיבורו ל-`.github/workflows/ci.yml`.
- [x] פיצול כל 24 הקבצים החורגים מ-`200` שורות למודולים ממוקדים (`0` חריגות תחת `services/`, `shared/`, `evals/`).
- [x] יצירת `shared/schemas_phase10.py` ופיצול `shared/events.py` + `shared/events_topics.py` עם 4 נושאי Kafka חדשים (`30` נושאים ב-`ALL_TOPICS`).

## שלב 10.1: MCP Security Firewall, Sandboxed CI Healer ו-HITL Rollback + Batch Approve
- [x] יצירת `services/mcp_server_service/mcp_firewall.py` וחיבורו ב-`ops_agent_service/mcp_client.py` (`MCP_FIREWALL_MODE`).
- [x] יצירת `services/ops_agent_service/sandbox_runner.py` (`E2B`/`Docker`/`Mock`) וחיבורו ב-`ci_healer.py`.
- [x] יצירת `services/hitl_service/rollback_handlers_ext.py`, `routers/batch_actions.py`, `notification_service/services/batch_commands.py` (`/approve_low`) והוספת 4 מדיניות HITL ל-`policies.yaml`.

## שלב 10.2: Bilingual RAG, Dense Semantic Cache, Persistent KG + BFS ו-ModelRouter Cache/EWMA
- [x] יצירת `services/search_service/bilingual_terms.py` ועדכון `query_rewriter.py` ו-`reranker.py` (`RERANKER_MODE`).
- [x] יצירת `services/ops_agent_service/semantic_cache_embedder.py` ו-`kg_store.py` ועדכון `semantic_cache.py` (בידוד `tenant_id`) ו-`knowledge_graph.py` (`traverse_blast_radius`).
- [x] יצירת `services/ops_agent_service/model_router_cache.py` ועדכון `model_router.py` (Context Caching, EWMA Latency, Budget Check).

## שלב 10.3: Playbook Compiler, Service Catalog (27 MCP Tools), Voice Summarizer ו-Alembic
- [x] יצירת `playbook_compiler.py`, `service_catalog.py`, `scheduler_service/playbook_runner.py`, `mcp_server_service/tools_catalog.py` ו-`notification_service/voice_summarizer.py`.
- [x] חשיפת `POST /api/v1/playbooks/compile` ו-`GET /api/v1/catalog/scorecards` ב-`ops_catalog.py`, ניתובם ב-`api_gateway/security.py`, רישום 3 כלי MCP ב-`tools_registry.py` (**27 כלים סה"כ**), חיבור `voice_summarizer` ב-`voice_reply.py` ו-`voice_briefing.py`, ומיגרציית Alembic `002_phase10_tables.py` (`kg_edges`, `playbooks`, `mcp_tool_pins`).

## שלב 10.4: Adversarial Consensus, Nightly Red-Team Fuzzer, 80 Evals, Grafana 25–28, Postman 15 ותיעוד
- [x] יצירת `adversarial_consensus.py` וחיבורו ל-`IncidentSREAgent` ו-`MarketAndPortfolioWatcherAgent` (`CONSENSUS_MIN_CONFIDENCE=0.65`).
- [x] יצירת `evals/redteam_fuzzer.py` וחיבורו ל-`.github/workflows/evals_nightly.yml`.
- [x] הרחבת `evals/datasets/` ל-**80 תרחישים דטרמיניסטיים** (`80/80` ב-`--strict`), פאנלי Grafana **25–28**, תיקייה **15** ב-Postman ועדכון `PRD.md`, `SPEC.md`, `PLAN.md`, `STATE.md` ו-`README.md`.

---

# PLAN — תוכנית ביצוע שלב 11: MCP Expansion (Tracks 1–4)

מדיניות Spec-First, תקרת `<=200` שורות לכל קובץ Python תחת `services/ops_agent_service/`, Allowlists לקריאה בלבד (`PermissionError`), `<untrusted_data>`, `@budget_tool_output()` ו-`in_memory_fallback` מלא.

## שלב 11A (Track 1): DevOps & Engineering MCP (`mcp_connectors_devops.py`)
- [x] הגדרת משתני סביבה ב-`config.py` וב-`.env.example` (`MCP_CONTEXT7_*`, `MCP_PLAYWRIGHT_CMD`, `MCP_SENTRY_URL`, `SENTRY_AUTH_TOKEN`, `MCP_DOCKER_CMD`).
- [x] מימוש `DevOpsMCPBundle` (`context7`, `playwright`, `sentry`, `docker`) ובדיקות `tests/test_phase11a_devops_mcp.py`.

## שלב 11B (Track 2): Social, Design & Product MCP (`mcp_connectors_social_product.py`)
- [x] הגדרת משתני סביבה ב-`config.py` וב-`.env.example` (`MCP_FIGMA_URL`, `MCP_LINEAR_URL`, `MCP_TELEGRAM_CMD`, `TELEGRAM_API_*`, `MCP_META_CMD`, `MCP_DISCORD_CMD`, `MCP_REDDIT_CMD`).
- [x] מימוש `SocialProductMCPBundle` (`figma`, `linear`, `telegram`, `threads`, `discord`, `reddit`) ובדיקות `tests/test_phase11b_social_product_mcp.py`.

## שלב 11C (Track 3): Travel, Health & Content MCP (`mcp_connectors_travel_health.py`)
- [x] הגדרת משתני סביבה ב-`config.py` וב-`.env.example` (`MCP_FLIGHTS_CMD`, `AMADEUS_*`, `MCP_STRAVA_CMD`, `STRAVA_*`, `MCP_GARMIN_CMD`, `MCP_RSS_CMD`).
- [x] מימוש `TravelHealthMCPBundle` (`flights`, `strava`, `garmin`, `rss`) ובדיקות `tests/test_phase11c_travel_health_mcp.py`.

## שלב 11D (Track 4): אינטגרציה ב-`mcp_connectors.py`, חיווט סוכנים ואימות
- [x] איחוד 3 החבילות ב-`MCPToolBundle` ו-`__all__` ב-`services/ops_agent_service/mcp_connectors.py`.
- [x] חיווט סוכנים ב-`agents.py`, `agents_sre.py`, `agents_creative_sales.py`, `agents_core.py`, `agents_personal.py`, `agents_business.py` ו-`agents_lifestyle.py` (כולם `<=200 LOC`).
- [x] אימות מלא (`ruff`, `pytest`, `evals --strict`, `docker compose config -q`, `<=200 LOC`) ועדכון `STATE.md`.

---

# PLAN — תוכנית ביצוע שלב 12: APEV Orchestrator (`Analyze → Plan → Execute → Verify`)

ענף עבודה: `feat/apev-orchestrator`

- [x] עדכון `docs/PRD.md`, `docs/SPEC.md`, `docs/PLAN.md` ו-`docs/STATE.md` (Spec-First).
- [x] הוספת הגדרות `APEV_*` ב-`services/ops_agent_service/config.py`, `.env.example` ו-`infra/k8s/base/configmap.yaml`.
- [x] מימוש `services/ops_agent_service/apev_orchestrator.py` ו-`services/ops_agent_service/routers/ops_apev.py` (`<=200 LOC`) וחיבור ב-`main.py`.
- [x] כתיבת `tests/test_apev_orchestrator.py` והרצת חבילת האימות המלאה (`ruff`, `pytest`, `evals --strict`, `check_line_limits.py`, `docker compose config -q`).
- [x] פתיחת Pull Request ב-GitHub ועדכון פריסת `ops-agent-service` ב-Kubernetes.

---

# PLAN — Phase 13 — Existing Agents Architecture Upgrades

מדיניות Spec-First, אכיפת תקרת `<=200 LOC` לכל קובץ Python חדש/מעודכן (`scripts/check_line_limits.py`), **0 שינויים ב-`app/`**, ותאימות לאחור מלאה.

## שלב 13.0: Spec-First Governance Docs
- [x] עדכון `docs/PRD.md`, `docs/SPEC.md`, `docs/PLAN.md` ו-`docs/STATE.md` בסעיף Phase 13 המכסה את 5 השדרוגים ו-5 קובצי הבדיקות.

## שלב 13.1: Dynamic Tool Filter (`FastOpsAgent`) & Two-Stage Domain Router (`OpsSupervisor`)
- [x] יצירת `services/ops_agent_service/tool_router.py` (`<=200 LOC`) ועדכון `config.py`, `agents.py` ו-`routers/ops_run.py` לסינון דינמי דו-לשוני ל-`<=8` כלים עם Fallback ותאימות `prompt=None`.
- [x] יצירת `services/ops_agent_service/domain_router.py` (`<=200 LOC`) ועדכון `agents.py` ו-`agents_core.py` לסיווג דומיינים דו-שלבי (~6–8 סוכנים פעילים במקום 27) עם תאימות מלאה לדגלי שלבים.
- [x] כתיבת `tests/test_tool_router.py` ו-`tests/test_domain_router.py`.

## שלב 13.2: Dynamic DAG Planner & Consensus Verifier (`APEVOrchestrator`)
- [x] יצירת `services/ops_agent_service/apev_planners.py` (`<=200 LOC`) עם `build_catalog_dag_planner` (`ServiceCatalog` + `domain_router`, `depends_on`, `agent_name`, `requires_hitl`, `replan` feedback) ו-`build_consensus_verifier`.
- [x] עדכון `services/ops_agent_service/apev_orchestrator.py` ו-`routers/ops_apev.py` וכתיבת `tests/test_apev_dag_consensus.py`.

## שלב 13.3: Real-Time Kafka SRE Swarm + KG Blast Radius (`IncidentSREAgent`)
- [x] יצירת `services/ops_agent_service/sre_dlq_client.py` (`<=200 LOC`) עם שליפת DLQ חיה (`3s` timeout + `in_memory_fallback`) ו-`enrich_incident_blast_radius` (`bfs_blast_radius`).
- [x] עדכון `services/ops_agent_service/agents_sre.py`, `event_swarm_router.py` (ניתוב `ops.dlq`/התראות SRE עם Debounce `60s` ו-`UNTRUSTED_DATA_SYSTEM_RULE`, ו-`shared/events_ext.py`) וכתיבת `tests/test_sre_swarm_blast_radius.py`.

## שלב 13.4: Adversarial Consensus (`security`/`release`) + Lightweight LLM Critic
- [x] הרחבת `shared/schemas_phase10.py`, יצירת `services/ops_agent_service/consensus_critics.py` (`<=200 LOC`) עם ביקורת דטרמיניסטית ל-`security`/`release` ו-`ENABLE_LLM_CRITIC` (`gemini-3.5-flash-lite`) ל-`HIGH`/`CRITICAL` עם Fallback שקט.
- [x] עדכון `adversarial_consensus.py`, `agents_security.py` (`AppSecTriageAgent`) ו-`agents_governance.py` (`ReleaseCaptainAgent`), וכתיבת `tests/test_consensus_security_release.py`.

## שלב 13.5: אימות מקצה לקצה (Mandatory CI/Governance Gates)
- [x] הרצת `python scripts/check_line_limits.py` (PASS — 22/22 קבצי Python `<=200 LOC`), `ruff check .` (0 errors), `pytest tests/ -v` (**423/423 passed** עם `tokenizers<1.0`), `python -m evals.runner --mode deterministic --strict` (**80/80**, `100%`) ו-`docker compose config -q` (PASS), ואימות `0` שינויים ב-`app/`.

---

# PLAN — Phase 14 — Specialist Agents Expansion & K8s Sync

מדיניות Spec-First, תקרת `<=200 LOC` לכל קובץ Python (`agents_phase14.py <= 120 LOC`), **0 עריכות ישירות ב-`agents.py`, `ops_run.py`, `ops_apev.py`, `apev_orchestrator.py` ו-`app/`**, ו-HITL לכל פעולת כתיבה.

## שלב 14.0: Spec-First Docs
- [x] עדכון `docs/PRD.md`, `docs/SPEC.md`, `docs/PLAN.md` ו-`docs/STATE.md` בסעיף Phase 14 (4 סוכנים מומחים, חיווט/קונפיגורציה, סנכרון K8s וממשל קוד).

## שלב 14.1: `QAPlaywrightAndE2EAgent` & `DatabaseAndMigrationGuardianAgent`
- [x] יצירת `services/ops_agent_service/agents_qa.py` (`155 LOC`) ו-`tests/test_agents_qa.py` (`92 LOC`) — `run_e2e_smoke_audit`, `build_qa_e2e_agent`, חיבור Playwright/Sentry/Context7 MCP ו-HITL (`qa_e2e_bug_issue`/`qa_release_hold`).
- [x] יצירת `services/ops_agent_service/agents_dba.py` (`180 LOC`) ו-`tests/test_agents_dba.py` (`99 LOC`) — `audit_migration_safety` (`dba_migration_review_issue` ב-`high`/`critical`), `analyze_query_plan_readonly` (`SELECT`-only + `LIMIT`), ו-`build_dba_guardian_agent`.

## שלב 14.2: `FitnessAndWellnessCoachAgent` & `EvalAndPromptQualityAgent`
- [x] יצירת `services/ops_agent_service/agents_fitness.py` (`173 LOC`) ו-`tests/test_agents_fitness.py` (`66 LOC`) — `build_daily_readiness_brief` (Strava + Garmin + Tomorrow.io + יומן -> `readiness_score 0..100` וסיכום עברי) ו-`build_fitness_wellness_agent`.
- [x] יצירת `services/ops_agent_service/agents_eval_quality.py` (`182 LOC`) ו-`tests/test_agents_eval_quality.py` (`126 LOC`) — `analyze_hitl_feedback_loop` (`3s` timeout + fallback, `eval_prompt_improvement_proposal` HITL-gated בלבד) ו-`build_eval_quality_agent`.

## שלב 14.3: Wiring, Config & Dependency Pin
- [x] יצירת `services/ops_agent_service/agents_phase14.py` (`95 LOC <= 120`), עדכון `domain_router.py` (`186 LOC`, מילות מפתח HE/EN), עדכון `config.py` (`119 LOC`, `phase14_agents_enabled`, `qa_e2e_timeout_seconds`, `dba_explain_limit`, `eval_quality_lookback_hours`), שמירת `tokenizers<1.0` ב-`requirements.txt`, ועדכון `tests/test_domain_router.py` (`148 LOC`).

## שלב 14.4: Kubernetes ConfigMap & Kustomize Sync
- [x] עדכון `infra/k8s/base/configmap.yaml` בבלוקי Phase 13 ו-Phase 14, ביקורת `ops-agent-service.yaml`, ואימות `kubectl kustomize infra/k8s/overlays/local` ו-`overlays/prod` (exit 0).

## שלב 14.5: אימות מלא (7 שערי אימות)
- [x] הרצת כל 7 שערי האימות בהצלחה: `check_line_limits.py` PASS (12/12 קבצי Python `<=200 LOC`), `ruff check .` (0 errors), `pytest tests/ -v` (**451/451 passed**), `evals.runner --mode deterministic --strict` (**80/80**, `100%`), `docker compose config -q` PASS, ו-`kubectl kustomize` (`local` + `prod` PASS), עם `0` עריכות ב-`app/`, `agents.py`, `ops_run.py`, `ops_apev.py`, `apev_orchestrator.py`.

---

# PLAN — Phase 15 — Self-Hosted Voice Task Agent

מדיניות Spec-First, תקרת `<=200 LOC` לכל קובץ Python (`scripts/check_line_limits.py`), **0 ספקי טלפוניה בתשלום** ו-**0 עריכות ב-`app/`**.

## שלב 15.1: מיקרוסרוויס `services/voice_agent/`
- [x] יצירת `services/voice_agent/{__init__,config,schemas,prompts,mcp_bridge,tools,worker}.py`, `requirements.txt` ו-`Dockerfile` (כולם `<=200 LOC`), עם LiveKit Agents, Gemini Live API, אישור קולי מפורש (`confirmed=True`) ו-`GET /health` בפורט `8081`.

## שלב 15.2: Gateway Voice Token & MCP SQLite Voice Tasks
- [x] יצירת `services/api_gateway/voice_token.py` (`POST /api/v1/voice/token` עם `X-Voice-Access-Key` / `launch_token` חד-פעמי + LiveKit JWT ל-15 דקות) וחיווט ב-`lifespan.py` ו-`main.py`.
- [x] יצירת `services/mcp_server_service/tools_voice_tasks.py` (התמדת SQLite ב-`VOICE_TASKS_DB_PATH`, ניתוב אופציונלי ל-APEV ופרסום `ops.run.completed`) ורישום `create_workspace_task` ו-`list_recent_tasks` ב-`tools_registry.py` (`27 -> 29` כלים).

## שלב 15.3: Telegram `/call` ו-Voice Task Dispatch
- [x] יצירת `services/notification_service/services/voice_call_handler.py` וחיווט `/call` ו-`"🎙️ שיחה קולית"` ב-`command_router.py` ו-`telegram_client.py` (אימות Allowlist + `launch_token` ל-120 שניות + 2 כפתורי פתיחה).
- [x] עדכון `services/notification_service/services/dispatcher.py` לעיצוב ושליחת אישורי `ops.run.completed` ממקור `voice_webrtc` לטלגרם.

## שלב 15.4: Mobile PWA, LiveKit, Docker Compose & Kustomize
- [x] יצירת `web/voice-pwa/` (עברית RTL, LiveKit WebRTC, Waveform, Wake Lock, Nginx proxy ו-Dockerfile) ו-`infra/livekit/livekit.yaml`.
- [x] עדכון `docker-compose.yml`, `.env.example`, מניפסטים של `infra/k8s/base/` ו-`overlays/local`, ו-`scripts/deploy-local.ps1`.

## שלב 15.5: בדיקות אוטומטיות, תיעוד ואימות מלא
- [x] יצירת `tests/voice_agent/{__init__,test_voice_token,test_voice_tools,test_telegram_call}.py` (16 בדיקות) ועדכון ספירת כלי ה-MCP ל-`29` ב-`tests/test_mcp_server.py` ו-`tests/test_mcp_new_tools.py`.
- [x] עדכון `docs/{PRD,SPEC,PLAN,STATE}.md` והרצת כלל שערי האימות (`ruff`, `check_line_limits.py`, `pytest`, `evals --strict`, `docker compose config`, `kubectl kustomize` `local` + `prod`).

---

# PLAN — Phase 16 — Enterprise Standards, AG-UI Control Plane & Autonomous Intelligence

מדיניות Spec-First, תקרת `<=200 LOC` לכל קובץ Python (`scripts/check_line_limits.py`), **0 עריכות ב-`app/`**, ותמיכה אופליין מלאה בבדיקות.

## שלב 16.0: Spec-First Governance Docs & Router Wiring
- [x] עדכון `docs/PRD.md`, `docs/SPEC.md`, `docs/PLAN.md` ו-`docs/STATE.md` בסעיף Phase 16 המכסה את כלל 6 המסלולים.
- [x] חיווט `services/api_gateway/ag_ui_router.py` ב-`services/api_gateway/main.py` ו-`services/auth_service/token_exchange_router.py` ב-`services/auth_service/main.py` (`<=200 LOC`).

## שלב 16.1: Track 1 — MCP `2026-07-28` Specification
- [x] יצירת `services/mcp_server_service/protocol_2026.py` (`188 LOC`) ו-`tasks_extension.py` (`191 LOC`), עדכון `server.py` (`193 LOC`), וכתיבת `tests/test_phase16_mcp_2026.py` (`171 LOC`).

## שלב 16.2: Track 2 — Ops Control Plane (`AG-UI` + `A2UI`)
- [x] יצירת `services/api_gateway/ag_ui_router.py` (`170 LOC`), תיקיית `web/control-plane/` (`index.html`, `styles.css`, `app.js`, `nginx.conf`, `Dockerfile`), וכתיבת `tests/test_phase16_control_plane.py` (`176 LOC`).

## שלב 16.3: Track 3 — Agentic Identity (`RFC 8693`/`8707`/`9207`, `CIMD`, `SPIFFE`) & OWASP 2026
- [x] יצירת `shared/token_exchange.py` (`178 LOC`), `services/auth_service/token_exchange_router.py` (`114 LOC`), `evals/owasp_agentic_2026.py` (`185 LOC`), וכתיבת `tests/test_phase16_identity_owasp.py` (`167 LOC`).

## שלב 16.4: Track 4 — Procedural Agent Skills (`SKILL.md` + `SkillScanner`)
- [x] יצירת `services/ops_agent_service/skill_scanner.py` (`173 LOC`) ו-`skill_registry.py` (`198 LOC`), וכתיבת `tests/test_phase16_skills_scanner.py` (`158 LOC`).

## שלב 16.5: Track 5 & Track 6 — OTel GenAI SemConv v0.1.0, Online Trace Eval & Shadow/Canary
- [x] יצירת `shared/genai_semconv.py` (`199 LOC`), `services/audit_service/online_trace_eval.py` (`183 LOC`), `services/ops_agent_service/shadow_router.py` (`175 LOC`), וכתיבת `tests/test_phase16_otel_shadow.py` (`190 LOC`).

## שלב 16.6: Docker Compose + Kubernetes Sync & Local K8s Rollout
- [x] הוספת `control-plane` (`8091:80`) ל-`docker-compose.yml`, הוספת משתני Phase 16 ב-`.env.example` וב-`infra/k8s/base/configmap.yaml`, יצירת `infra/k8s/base/services/control-plane.yaml`, עדכון `kustomization.yaml`, `ingress.yaml`, `overlays/local/kustomization.yaml` ו-`infra/k8s/scripts/deploy-local.ps1`, ופריסה חיה ב-K8s המקומי (`control-plane` ו-`api-gateway` `1/1 Running`).

## שלב 16.7: אימות מלא (6 שערי `AGENTS.md` + Kustomize)
- [x] הרצת `check_line_limits.py` (PASS, `0` חריגות `>200 LOC`), `ruff check .` (0 errors), `pytest tests/ -v` (**518/518 passed**), `evals.runner --mode deterministic --strict` (**80/80**, `100%`), `docker compose config -q` (exit 0), `kubectl kustomize` (`local` + `prod` exit 0), ואימות `git diff --name-only app/` ריק.

# PLAN — Phase 17 — Autonomous Resilience, Multimodal Ops & Verifiable Governance

מדיניות Spec-First, תקרת `<=200 LOC` לכל קובץ Python (`scripts/check_line_limits.py`), **0 עריכות ב-`app/`**, ותמיכה אופליין מלאה בבדיקות.

## שלב 17.0: Spec-First Governance Docs & Shared Schemas
- [x] עדכון `docs/PRD.md`, `docs/SPEC.md`, `docs/PLAN.md` ו-`docs/STATE.md` בסעיף Phase 17 המכסה את כלל 7 המסלולים.
- [x] יצירת `shared/schemas_phase17.py` (`<=200 LOC`) ועדכון `shared/events_topics.py` עם 4 נושאי Kafka חדשים (`eval.regression.detected`, `budget.threshold.breached`, `chaos.gameday.completed`, `audit.receipt.signed`).

## שלב 17.1: Track 1 — MCP URL-Mode Elicitation & Gateway Enforcement
- [x] יצירת `services/mcp_server_service/elicitation_store.py` (`<=200 LOC`, Redis + HMAC + `url` mode enforcement + In-Memory Fallback) וחיווטו ל-`protocol_2026.py` / `server.py`.
- [x] יצירת `services/api_gateway/mcp_routing_middleware.py` (`<=200 LOC`, Rate-Limit & Cache ע"פ `Mcp-Method`/`Mcp-Name`/`ttlMs`/`cacheScope`) וחיווטו ב-`api_gateway/main.py`.
- [x] כתיבת `tests/test_phase17_elicitation_gateway.py` (`<=200 LOC`).

## שלב 17.2: Track 2 — AG-UI Time-Travel Debugger & Fork-and-Replay
- [x] יצירת `services/audit_service/time_travel.py` (`<=200 LOC`) וחשיפת `GET /audit/traces/{trace_id}/checkpoints` ו-`POST /audit/traces/{trace_id}/fork` ב-`audit_service/main.py`.
- [x] יצירת `services/api_gateway/ag_ui_timetravel.py` (`<=200 LOC`) לחשיפת `POST /api/v1/ag-ui/fork` ב-SSE ועדכון `web/control-plane/` בפאנל Timeline + Diff.
- [x] כתיבת `tests/test_phase17_time_travel.py` (`<=200 LOC`).

## שלב 17.3: Track 3 — Voice PWA Live Vision & Screen-Share Ops
- [x] יצירת `services/voice_agent/vision_bridge.py` (`<=200 LOC`, `<=1 fps`, `<=512KB`, `diagnose_shared_screen`) וחיווטו ל-`services/voice_agent/worker.py`.
- [x] הוספת כפתור Opt-in לשיתוף מסך/מצלמה ואינדיקטור שידור חי ב-`web/voice-pwa/`.
- [x] כתיבת `tests/test_phase17_voice_vision.py` (`<=200 LOC`).

## שלב 17.4: Track 4 — Closed-Loop Prompt & Router Self-Optimizer
- [x] יצירת `services/ops_agent_service/prompt_optimizer.py` (`<=200 LOC`, מאזין לדריפט, מריץ `ShadowCanaryRouter` + `evals`, מגיש `prompt_promote_proposal` ל-HITL).
- [x] הוספת מדיניות `prompt_promote_proposal` (`MEDIUM`, `allow_auto_approve: false`) ב-`services/hitl_service/policies.yaml`.
- [x] כתיבת `tests/test_phase17_prompt_optimizer.py` (`<=200 LOC`).

## שלב 17.5: Track 5 — Per-Tenant Token Hard-Caps & Auto-Downgrade
- [x] יצירת `services/ops_agent_service/budget_enforcer.py` (`<=200 LOC`, Redis Sliding Window, `75%` auto-downgrade ל-`gemini-3.5-flash-lite`, `100%` halt + HITL) וחיווטו ל-`model_router.py` ו-`telemetry.py`.
- [x] כתיבת `tests/test_phase17_budget_enforcer.py` (`<=200 LOC`).

## שלב 17.6: Track 6 — Agentic Chaos & GameDay Engine
- [x] יצירת `services/ops_agent_service/chaos_injector.py` (`<=200 LOC`, חסום קשיח ב-`APP_ENV=prod`) ו-`evals/chaos_gameday.py` (`<=200 LOC`, חישוב MTTR ו-Resilience Scorecard ב-`service_catalog.py`).
- [x] כתיבת `tests/test_phase17_chaos_gameday.py` (`<=200 LOC`).

## שלב 17.7: Track 7 — Cryptographic HITL Ledger & Outbound A2A Client Mesh
- [x] יצירת `services/audit_service/ledger_signer.py` (`<=200 LOC`, `SHA-256` Hash Chain + `JWS`) וחשיפת `GET /audit/verify-chain` ב-`audit_service/main.py` וב-`api_gateway`.
- [x] יצירת `services/ops_agent_service/a2a_client_mesh.py` (`<=200 LOC`, גילוי `agent-card.json`, Allowlist, `RFC 8693` Delegation, עטיפת `<untrusted_data>`).
- [x] כתיבת `tests/test_phase17_ledger_a2a_mesh.py` (`<=200 LOC`).

## שלב 17.8: Config, Observability, Evals, Postman & Full Verification
- [x] עדכון `.env.example`, `docker-compose.yml`, `infra/k8s/base/configmap.yaml`, פאנלי Grafana `29–32`, תיקייה `17` ב-Postman והרחבת `evals/datasets/` ל-**90 תרחישים דטרמיניסטיים**.
- [x] הרצת 6 שערי האימות של `AGENTS.md`: `check_line_limits.py` (`0` חריגות `>200 LOC`), `ruff check .`, `pytest tests/ -v`, `evals.runner --mode deterministic --strict` (`90/90`), `docker compose config -q`, `kubectl kustomize` (`local` + `prod`), ואימות `git diff --name-only app/` ריק.

# PLAN — Phase 18 — Local PC Ops Bridge (Layer 1: Safe Files, Apps & Governed PowerShell)

מדיניות Spec-First, תקרת `<=200 LOC` לכל קובץ Python (`scripts/check_line_limits.py`), **0 עריכות ב-`app/`**, אפס הרצת Shell חופשי, ותמיכה אופליין מלאה בבדיקות.

## שלב 18.0: Spec-First Governance Docs & Shared Schemas
- [x] עדכון `docs/PRD.md`, `docs/SPEC.md`, `docs/PLAN.md`, `docs/STATE.md` ויצירת `docs/phases/PROMPT_PHASE18_LOCAL_PC_OPS_BRIDGE.md`.
- [x] יצירת `shared/schemas_phase18.py` (`<=200 LOC`) ועדכון `shared/events_topics.py` ב-3 נושאי Kafka (`pc.action.requested`, `pc.action.executed`, `pc.bridge.killed`).

## שלב 18.1: Track 1 — Native Windows Local PC Bridge (`services/local_pc_bridge/`)
- [x] יצירת `services/local_pc_bridge/{__init__,config,security_guard,executors,main}.py` (כל קובץ `<=200 LOC`, Bind קשיח ל-`127.0.0.1`, HMAC אנטי-Replay, Folder/App/PS-Alias Allowlists, Hard Deny-List ו-Kill Switch).
- [x] יצירת סקריפט הפעלה `scripts/start_pc_bridge.ps1` וכתיבת `tests/test_phase18_pc_bridge_security.py` (`<=200 LOC`).

## שלב 18.2: Track 2 — MCP Gateway PC Tools & HITL v2 Governance
- [x] יצירת `services/mcp_server_service/tools_pc_bridge.py` (`<=200 LOC`, 5 כלים + `InMemoryPCBridgeClient`) ורישומם ב-`tools_registry_ext.py` (`29 -> 34` כלים).
- [x] יצירת `services/hitl_service/handlers_phase18.py` (`<=200 LOC`), עדכון `services/hitl_service/policies.yaml` (`pc_file_organize`, `pc_app_launch`, `pc_powershell_run` כ-`CRITICAL`), וכתיבת `tests/test_phase18_mcp_hitl_pc.py` (`<=200 LOC`).

## שלב 18.3: Track 3 — `LocalPCOpsAgent` & Telegram `/pc` Commands
- [x] יצירת `services/ops_agent_service/agents_pc_ops.py` (`<=200 LOC`, סוכן #34 + `<untrusted_data>`) ועדכון `domain_router.py` (`<=200 LOC`).
- [x] יצירת `services/notification_service/services/pc_commands.py` (`<=200 LOC`, `/pc status|apps|stop`) וחיווטו ב-`command_router.py`, וכתיבת `tests/test_phase18_agent_telegram_pc.py` (`<=200 LOC`).

## שלב 18.4: Config, Postman 18, Evals (`96/96`) & Full Verification
- [x] עדכון `.env.example`, `docker-compose.yml` (`host.docker.internal`), `infra/k8s/base/configmap.yaml`, `infra/k8s/base/secret.example.yaml` (`PC_BRIDGE_SECRET`), תיקייה `18` ב-Postman, והרחבת `evals/datasets/` ל-**96 תרחישים דטרמיניסטיים**.
- [x] הרצת כל 8 שערי האימות של `AGENTS.md`: `check_line_limits.py` (`0` חריגות `>200 LOC`), `ruff check .`, `pytest tests/ -v` (**560/560 passed**), `evals.runner --mode deterministic --strict` (`96/96`), `docker compose config -q`, `kubectl kustomize` (`local` + `prod`), ואימות `git diff --name-only app/` ריק.

---

# PLAN — Phases 19–23 — Service Expansion Suite

מדיניות Spec-First, תקרת `<=200 LOC` לכל קובץ Python (`scripts/check_line_limits.py`), **0 עריכות ב-`app/`**, כיסוי אופליין מלא ב-CI, והרחבה מדורגת מ-`96/96` ל-`116/116` Evals דטרמיניסטיים.

## שלב 19.0–19.4: Phase 19 — `webhook_ingestion_service` (`:8010`) (✅ הושלם ואומת)
- [x] עדכון מסמכי Spec-First (`PRD.md`, `SPEC.md`, `PLAN.md`, `STATE.md`, `docs/phases/PROMPT_PHASES19_23_SERVICE_EXPANSION.md`).
- [x] יצירת `shared/schemas_phase19.py` (`82 LOC`) ועדכון `shared/events_topics.py` (`90 LOC`: `webhook.received`, `webhook.rejected`, `webhook.dlq.replayed`) ו-`shared/rbac_matrix.py` (`134 LOC`).
- [x] בניית `services/webhook_ingestion_service/{__init__(26),config(57),verifiers(179),dedup(139),dlq_replay(188),main(196)}.py` + `Dockerfile` (`14`) + `requirements.txt` (`8`) + חיווט Proxy ב-`api_gateway` (`webhooks_proxy.py`, `73 LOC`).
- [x] הוספת `tools_webhooks.py` (`155 LOC`, `tools_registry_ext.py` `157 LOC`: `34 -> 36` כלי MCP), `handlers_phase19.py` (`134 LOC`) ומדיניות `webhook_dlq_replay` (`HIGH`, `ttl_seconds: 900`, `allow_auto_approve: false`) ב-`policies.yaml` (`200 LOC`), עדכון `.env.example`, `docker-compose.yml` ו-`infra/k8s/base/` (`webhook-ingestion-service.yaml`, `64` שורות).
- [x] כתיבת `tests/test_phase19_webhook_ingestion.py` (`199 LOC`), עדכון 7 בדיקות קיימות (`34 -> 36`), תיקייה `19 - Webhook Ingestion (Phase 19)` (`5` בקשות; `11` תיקיות) ב-Postman, הרחבת `evals/datasets/` ל-**`100/100`** (`evals/scorers.py` `132 LOC`), ואימות 8 שערי `AGENTS.md`: `check_line_limits.py` PASS, `ruff check .` PASS (`0` errors), `pytest tests/ -v` (**571 passed**, `1` warning קדם-קיים), `evals --strict` (**100/100**), `docker compose config -q` PASS, `kubectl kustomize` `local` + `prod` PASS, ו-**`0` עריכות ב-`app/`**.

## שלב 20.0–20.4: Phase 20 — `document_ingestion_service` (`:8011`) (✅ הושלם ואומת)
- [x] יצירת `shared/schemas_phase20.py` (`89 LOC`), עדכון `shared/events_topics.py` (`97 LOC`: `doc.uploaded`, `doc.ingested`, `doc.failed`) ו-`shared/rbac_matrix.py` (`140 LOC`), ומיגרציית `Alembic 003` (`services/scheduler_service/alembic/versions/003_phase20_documents.py`, `64 LOC`, טבלת `ingested_documents`).
- [x] בניית `services/document_ingestion_service/{__init__(49),config(46),ocr_engine(150),parsers(148),store(190),main(146)}.py` + `Dockerfile` (`14`) + `requirements.txt` (`9`) + חיבור `doc.ingested` לאינדוקס ב-`services/rag_service/doc_listener.py` (`65 LOC`) ו-`main.py` (`191 LOC`).
- [x] הוספת `tools_documents.py` (`186 LOC`, `tools_registry_ext.py` `177 LOC`: `36 -> 39` כלי MCP), סוכן #35 (`DocumentIngestionAgent`) ב-`agents_documents.py` (`144 LOC`) + `domain_router.py` (`179 LOC`), קליטת מסמכים מטלגרם (`document_forwarder.py` `154 LOC` + `command_router.py` `191 LOC`), וסנכרון `.env.example`/`docker-compose.yml`/`infra/k8s/base/` (`document-ingestion-service.yaml`, `79` שורות).
- [x] כתיבת `tests/test_phase20_document_ingestion.py` (`188 LOC`), עדכון 8 בדיקות קיימות (`36 -> 39`), תיקייה `20 - Document Ingestion (Phase 20)` (`5` בקשות; `12` תיקיות) ב-Postman, הרחבת `evals/datasets/` ל-**`104/104`** (`evals/scorers.py` `135 LOC`), ואימות 8 שערי `AGENTS.md`: `check_line_limits.py` PASS, `ruff check .` PASS (`0` errors), `pytest tests/ -v` (**576 passed**, `2` warnings), `evals --strict` (**104/104**), `docker compose config -q` PASS, `kubectl kustomize` `local` + `prod` PASS, ו-**`0` עריכות ב-`app/`**.

## שלב 21.0–21.4: Phase 21 — `memory_consolidation_service` (`:8012`) (✅ הושלם ואומת)
- [x] יצירת `shared/schemas_phase21.py` (`68 LOC`), עדכון `shared/events_topics.py` (`104 LOC`: `memory.consolidated`, `memory.conflict.resolved`, `memory.purged`) ו-`shared/rbac_matrix.py` (`146 LOC`), והוספת טבלת `consolidated_memories` ל-`Alembic 003` (`services/scheduler_service/alembic/versions/003_phase20_documents.py`, `101 LOC`).
- [x] בניית `services/memory_consolidation_service/{__init__(37),config(39),extractor(149),conflict_resolver(78),store(191),main(155)}.py` + `Dockerfile` (`14`) + `requirements.txt` (`10`) (חסימת PII/סודות, סף ביטחון `>=0.65`, פתרון סתירות `superseded_by`, `decay_score`, בידוד `tenant_id`, וסנכרון `ChromaDB`).
- [x] הוספת `tools_memory.py` (`174 LOC`, `tools_registry_ext.py` `197 LOC`: `39 -> 42` כלי MCP), `handlers_phase21.py` (`110 LOC`) ומדיניות `memory_forget_fact` (`MEDIUM`, `ttl_seconds: 900`, `allow_auto_approve: false`) ב-`policies.yaml` (`205` שורות), פקודות `/memory list|search|forget` (`memory_commands.py` `139 LOC` + `command_router.py` `194 LOC`), וסנכרון `.env.example`/`docker-compose.yml`/`infra/k8s/base/` (`memory-consolidation-service.yaml`, `79` שורות).
- [x] כתיבת `tests/test_phase21_memory_consolidation.py` (`194 LOC`), עדכון 9 בדיקות קיימות (`39 -> 42`), תיקייה `21 - Memory Consolidation (Phase 21)` (`5` בקשות; `13` תיקיות) ב-Postman, הרחבת `evals/datasets/` ל-**`108/108`** (`evals/scorers.py` `138 LOC`), ואימות 8 שערי `AGENTS.md`: `check_line_limits.py` PASS, `ruff check .` PASS (`0` errors), `pytest tests/ -v` (**581 passed**, `2` warnings קדם-קיימים), `evals --strict` (**108/108**), `docker compose config -q` PASS, `kubectl kustomize` `local` + `prod` PASS, ו-**`0` עריכות ב-`app/`**.

## שלב 22.0–22.4: Phase 22 — `local_pc_bridge` Layer 2 (Governed GUI & Screen Automation) (✅ הושלם ואומת)
- [x] יצירת `shared/schemas_phase22.py` (`79 LOC`) ועדכון `shared/events_topics.py` (`111 LOC`: `pc.gui.requested`, `pc.gui.executed`, `pc.screen.captured`) ו-`shared/rbac_matrix.py` (`153 LOC`).
- [x] הרחבת `services/local_pc_bridge/` עם `gui_guard.py` (`98 LOC`: Hard Deny-List בלתי-עקיף לפני `PC_ALLOWED_GUI_WINDOWS` + מיסוך PII + `bound_resolution`), `gui_executors.py` (`139 LOC`: `dry_run=True` + Offline Mock), `config.py` (`159 LOC`: bind קשיח ל-`127.0.0.1:8787`) ו-`main.py` (`195 LOC`: `/pc/gui/{windows,screen,action}` מאובטחי HMAC + Kill Switch `503`).
- [x] הוספת `tools_pc_bridge_gui.py` (`142 LOC`), `tools_registry_phase22.py` (`59 LOC`) + `tools_registry_ext.py` (`199 LOC`: `42 -> 45` כלי MCP), `handlers_phase22.py` (`141 LOC`), `hitl_service/Dockerfile` (`17` שורות, COPY `ledger_signer.py`), מדיניות `pc_gui_action` (`CRITICAL`, `allow_auto_approve: false`, `ttl_seconds: 600`, חתימת `AuditLedgerSigner`) ב-`policies.yaml` (`210` שורות), פקודות `/pc windows|screen` (`pc_gui_commands.py` `89 LOC` + `pc_commands.py` `181 LOC`), וסנכרון `.env.example`/`docker-compose.yml`/`infra/k8s/base/configmap.yaml`.
- [x] כתיבת `tests/test_phase22_pc_bridge_gui.py` (`178 LOC`), עדכון 10 בדיקות קיימות (`42 -> 45`), תיקייה `22 - Local PC Bridge Layer 2 (Phase 22)` (`5` בקשות; `14` תיקיות) ב-Postman, הרחבת `evals/datasets/` ל-**`112/112`** (`evals/scorers.py` `141 LOC`), ואימות 8 שערי `AGENTS.md`: `check_line_limits.py` PASS, `ruff check .` PASS (`0` errors), `pytest tests/ -v` (**586 passed**, `2` warnings קדם-קיימים), `evals --strict` (**112/112**), `docker compose config -q` PASS, `kubectl kustomize` `local` + `prod` PASS, ו-**`0` עריכות ב-`app/`**.

## שלב 22.5: Live PC Screenshot & Telegram `sendPhoto` (✅ הושלם ואומת)
- [x] עדכון `shared/schemas_phase22.py` (`80 LOC`: `image_base64: str | None = None`, `mode: str = "dry_run"`), `services/local_pc_bridge/gui_executors.py` (`171 LOC`: בדיקת Hard Deny-List לחלון מבוקש ופעיל + `PIL.ImageGrab.grab()` בזיכרון `<=1280x720`, JPEG `<=512KB`), ו-`requirements.txt` (`pillow>=10.0.0`).
- [x] שדרוג `services/notification_service/services/{pc_gui_commands(126),telegram_client(200)}.py` ו-`main.py` (`109 LOC`) לתמיכה ב-`sendPhoto` (Multipart), `dry_run=False` כש-`PC_GUI_OFFLINE_MOCK=false`, ושמירת `403`/`503`.
- [x] הוספת בדיקות אופליין ב-`tests/test_phase22_5_live_screenshot.py` (`176 LOC`), עדכון `tests/test_phase22_pc_bridge_gui.py` (`178 LOC`), ואימות 8 שערים: `603 passed`, `0 warnings`, `116/116` evals, `0` חריגות שורות, `0` עריכות ב-`app/`.

## שלב 23.0–23.4: Phase 23 — `israel_lifeops_service` (`:8013`) & `IsraelLifeOpsAgent` (#36) (✅ הושלם ואומת)
- [x] יצירת `shared/schemas_phase23.py` (`79 LOC`) ועדכון `shared/events_topics.py` (`116 LOC`: `lifeops.il.alert`, `lifeops.il.briefing`) ו-`shared/rbac_matrix.py` (`160 LOC`).
- [x] בניית `services/israel_lifeops_service/{__init__(22),config(48),transit_gtfs(78),packages_il(91),dining_ontopo(110),prices_il(104),main(99)}.py` + `Dockerfile` (`14`) + `requirements.txt` (`6`) (Read-Only, `auto_booking: false`, `https://ontopo` בלבד, `<untrusted_data>`, `IL_LIFEOPS_OFFLINE_FALLBACK=true`).
- [x] הוספת `tools_israel_lifeops.py` (`191 LOC`), `tools_registry_phase23.py` (`65 LOC`) + `tools_registry_phase22.py` (`61 LOC`: `45 -> 49` כלי MCP, `40 -> 44` מחברי Read-Only), סוכן #36 (`IsraelLifeOpsAgent`) ב-`agents_israel_lifeops.py` (`140 LOC`) + `domain_router.py` (`185 LOC`), עבודת בוקר ב-`services/scheduler_service/il_lifeops_jobs.py` (`124 LOC`) + `runner.py` (`194 LOC`) + `main.py` (`129 LOC`), ופקודות `/il transit|pkg|eat|prices` (`il_commands.py` `103 LOC` + `command_router.py` `197 LOC`).
- [x] כתיבת `tests/test_phase23_israel_lifeops.py` (`121 LOC`), עדכון 11 בדיקות קיימות (`45 -> 49`), תיקייה `23 - Israel Life-Ops (Phase 23)` (`5` בקשות; `15` תיקיות) ב-Postman, הרחבת `evals/datasets/` ל-**`116/116`** (`evals/scorers.py` `145 LOC`), סנכרון `.env.example`/`docker-compose.yml`/`infra/k8s/base/` (`israel-lifeops-service.yaml`, `64` שורות, `secret.example.yaml` placeholders בלבד), ואימות 8 שערי `AGENTS.md`: `check_line_limits.py` PASS, `ruff check .` PASS (`0` errors), `pytest tests/ -v` (**591 passed**, `2` warnings קדם-קיימים), `evals --strict` (**116/116**), `docker compose config -q` PASS, `kubectl kustomize` `local` + `prod` PASS, ו-**`0` עריכות ב-`app/`**.
