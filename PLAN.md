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
