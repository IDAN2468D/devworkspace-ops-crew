# STATE — מצב פרויקט נוכחי (`devworkspace-ops-crew`)

- **ענף פעיל:** `feat/phase6-mongo-audit-replay`
- **תאריך עדכון אחרון:** `2026-12-03`
- **סטטוס כללי:** ✅ כל שלבי הפיתוח כולל **שדרוג v2.0 (Phases 1–5)** הושלמו ואומתו בהצלחה (`191 passed` ב-`pytest`, `ruff check .` נקי, `30/30` Deterministic Evals ו-`15/15` PR Smoke Evals, `docker compose config -q` תקין, 11 תיקיות Postman / 54 בקשות).

## מיפוי שימושים בתיקיית `app/` (מונולית מורשת — ביקורת Phase 1.1)
| קובץ תלוי | שימוש ב-`app/` | סטטוס |
| :--- | :--- | :--- |
| `services/**` | **0 הפניות** ל-`app.*` (אומת ב-`git grep`) | מנותק לחלוטין מהמונולית |
| `Dockerfile` (שורש) | `uvicorn app.main:app` | מורשה — ייצור רץ מ-`services/*/Dockerfile` ב-`docker-compose.yml` וב-`infra/k8s/` |
| `tests/conftest.py` (שורות 14–19) | Fixtures ל-`app.{auth,db,hitl,main,rag,tools}` | נשמר לתאימות לאחור (`AGENTS.md` כלל 4) עם `USE_REAL_MCP=false` מבודד |
| `tests/test_api.py`, `tests/test_auth.py`, `tests/test_hitl.py`, `tests/test_rag.py` | 4 קובצי בדיקות מונולית קיימים (10 שורות import סה"כ ב-`tests/`) | עוברות 100% ללא שבירה — `app/` נשמרת שלמה בכוונה |
| קובצי בדיקות המיקרוסרוויסים (`tests/test_*.py`) | בדיקות `services/`, `shared/` ו-`evals/` (סה"כ 191 טסטים) | מקור האמת המרכזי |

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
- [x] שדרוג v2.0 — Phase 1 (חוב טכני, מודולריות ו-Alembic): ביקורת `app/` (נשמרה לתאימות לאחור של 4 טסטים), פיצול `notification_service`, `ops_agent_service/tools/`, `scheduler_service` ו-`hitl_service`, והטמעת מיגרציות `Alembic` ב-`auth_service`, `hitl_service` (`001`→`002`) ו-`scheduler_service` + `initContainers` ב-Kubernetes.
- [x] שדרוג v2.0 — Phase 2 (RAG v2 ו-Cache Invalidation): Parent-Child Chunking (`chunker.py`, `store.py`), Query Rewriting (`query_rewriter.py`) + CRAG thresholds (`0.72`/`0.40`) ו-Fallback חי ל-MCP ב-`agents.py`, וניקוי דינמי של Semantic Cache דרך `rag.documents.updated` ו-Redis `PIPELINE` (`cache:doc_deps:{doc_id}`).
- [x] שדרוג v2.0 — Phase 3 (אבטחת סוכנים, חוסן ו-HITL v2): בידוד `<untrusted_data>` נגד Indirect Prompt Injection (`guardrails.py`, `webhooks.py`, `context_manager.py`), אכיפת `Tool RBAC` + Pydantic (`shared/rbac.py`, `tools/`), Circuit Breaker (`model_router.py`), דחיסת פלטי כלים `>2000` טוקנים (`context_manager.py`), ושדרוג `hitl_service` (`CRITICAL`, `ttl_seconds=1800`, `dry_run_preview`, `idempotency_key` ייחודי, `verify_rollback_ready`).
- [x] שדרוג v2.0 — Phase 4 (Closed-Loop Evals & Counterfactual Replay): הוספת `POST /audit/replay/compare` (`counterfactual.py`, `replay.py`, `main.py`) מחובר ל-`LLMJudge`, סימון אוטומטי `eval_candidate: true` וייצוא JSONL ישיר ל-`evals/datasets/` (`mongo_store.py`), הוספת `--smoke` ו-`--min-pass-rate 0.85` ב-`evals/runner.py` ו-Job `pr-smoke-evals` ב-`.github/workflows/ci.yml`, ובקשת Postman חדשה בתיקייה 11 (סה"כ 54 בקשות).
- [x] שדרוג v2.0 — Phase 5 (Debouncing, Voice/Avatar Streaming & AI Observability): איגוד התראות `60s` מבוסס Redis (`debouncer.py`, `channels.py`), סטרימינג משפטים SSE → TTS/Simli (`sse_proxy.py`, `voice_reply.py`, `simli_avatar.py`), הזרקה/חילוץ W3C `traceparent` ב-Kafka (`shared/events.py`) וב-MCP JSON-RPC (`mcp_client.py`), ופאנלים/התראות AI חדשים ב-`ops_crew_overview.json` וב-`alert_rules.yml`.
