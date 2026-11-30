# PLAN — תוכנית ביצוע מדורגת (שלב 5 — `devworkspace-ops-crew`)

כל פקודות הטרמינל מותאמות לסביבת Windows / Antigravity עם הקידומת `cmd /c`. ענף עבודה מומלץ: `feat/phase5-enterprise-ai-platform`

## שלב 5.1: Streaming (`SSE`), Semantic Cache ו-Model Fallback (ימים 1–3)

- [ ] הוספת סכמות `SSEEvent` ו-`CacheMetadata` ב-`shared/schemas.py`.
- [ ] יצירת `services/ops_agent_service/semantic_cache.py` (עד 200 שורות) — Cache סמנטי ב-`Redis` עם `in-memory fallback` לטסטים ומדדי `semantic_cache_hits_total`.
- [ ] יצירת `services/ops_agent_service/model_router.py` (עד 200 שורות) — מנגנון Fallback בין מודלים עם Exponential Backoff ומדד `agent_model_fallbacks_total`.
- [ ] יצירת `services/ops_agent_service/streaming.py` ו-`services/api_gateway/sse_proxy.py` (כל אחד עד 200 שורות) וחשיפת `POST /api/v1/ops/run/stream`.
- [ ] שדרוג `services/notification_service/main.py` לתמיכה ב-Live Progress (`editMessageText` עם Throttling).
- [ ] כתיבת `tests/test_streaming_and_resilience.py` ואימות `pytest`.

## שלב 5.2: HITL v2 — Policy Engine, Edit, TTL, Idempotency ו-Undo (ימים 4–5)

- [ ] יצירת `services/hitl_service/policies.yaml` ו-`services/hitl_service/policy_engine.py` (עד 200 שורות) לסיווג `LOW`/`MEDIUM`/`HIGH`.
- [ ] יצירת `services/hitl_service/rollback.py` (עד 200 שורות) למימוש פעולות פיצוי (`gmail_draft`, `calendar_event_create`).
- [ ] עדכון `services/hitl_service/db.py` ו-`main.py` להוספת `PATCH /api/v1/hitl/{action_id}`, `POST /api/v1/hitl/{action_id}/undo`, תמיכה ב-`Idempotency-Key` ושדה `expires_at` + פרסום `hitl.action.expired`.
- [ ] חיבור Reply-to-Edit בטלגרם (`notification-service`) וייבוא בקשות חדשות לתיקיית `04 - HITL` ב-Postman.
- [ ] כתיבת `tests/test_hitl_v2.py` (בדיקת חסימת `HIGH` מ-`auto_approve`, עריכה, פקיעה, אידמפוטנטיות ו-Undo).

## שלב 5.3: Telegram Multimodal ו-Event-Driven CI Self-Healing (ימים 6–8)

- [ ] יצירת `services/notification_service/multimodal.py` (עד 200 שורות) לטיפול ב-`message.voice` (תמלול Audio) וב-`message.photo` (אבחון צילומי מסך + הפקדת `github_issue`).
- [ ] יצירת `services/ops_agent_service/ci_healer.py` (עד 200 שורות) — צרכן Kafka על `webhook.github.received` המבצע אבחון שורש תקלה מול `PR Diff` ו-`SPEC` ומפרסם `ci.diagnosis.ready`.
- [ ] חיבור `notification-service` ל-`ci.diagnosis.ready` לשליחת תקציר כשל CI + כפתורי אישור בטלגרם.
- [ ] כתיבת `tests/test_multimodal_and_ci_healer.py` (במצב `dry_run` מבודד ללא קריאות חיצוניות).

## שלב 5.4: RAG v2 (`Reranking` + `Incremental Sync`) ו-Hybrid Evals (`LLM-as-a-Judge`) (ימים 9–10)

- [ ] יצירת `services/rag_service/sync_tracker.py` (עד 200 שורות) למעקב `SHA-256` ומניעת אינדוקס כפול.
- [ ] יצירת `services/search_service/reranker.py` (עד 200 שורות) לדירוג מחדש אחרי `RRF` והחזרת אובייקטי `Citation`.
- [ ] יצירת `evals/llm_judge.py` ו-`evals/history_store.py` (עד 200 שורות כל אחד) ועדכון `evals/runner.py` לתמיכה ב-`--mode live` ו-`--compare-baseline`.
- [ ] יצירת `.github/workflows/evals_nightly.yml` להרצת Hybrid Evals מתוזמנת ושמירת דוחות Regression כ-Artifact.
- [ ] כתיבת `tests/test_rag_v2_and_evals_live.py`.

## שלב 5.5: OpenTelemetry Distributed Tracing, Grafana Provisioning ו-Multi-Tenant RBAC (ימים 11–13)

- [ ] יצירת `shared/tracing.py` (עד 200 שורות) וחיבור `init_tracing` בכל 9 השירותים כולל שרשור `traceparent` ב-`httpx` וב-`Kafka`.
- [ ] יצירת `infra/grafana/provisioning/` (`datasources.yml`, `dashboards.yml`, `ops_crew_overview.json`) ו-`infra/prometheus/alert_rules.yml`.
- [ ] הוספת שירות `tempo` (או `jaeger`) ל-`docker-compose.yml` ול-`infra/k8s/base/infra/tracing.yaml`.
- [ ] יצירת `shared/rbac.py` (עד 200 שורות), הרחבת JWT ב-`auth-service` (`role`, `tenant_id`), אכיפה ב-`api-gateway` וב-`mcp-server-service`, ובידוד `tenant_id` ב-`hitl_db`, `scheduler_db`, `ChromaDB` ו-`Elasticsearch`.
- [ ] כתיבת `tests/test_tracing_and_rbac.py`.

## שלב 5.6: אימות מקצה לקצה, תיעוד ועדכון `STATE.md` (יום 14)

- [ ] הרצת חבילת האימות המלאה (Windows / CI):

```bash
cmd /c uvx ruff check .
cmd /c uv run --with-requirements requirements.txt pytest tests/ -v
cmd /c uv run --with-requirements requirements.txt python -m evals.runner --mode deterministic --strict
cmd /c docker compose config -q
```

- [ ] אימות שכל קובץ Python חדש תחת `services/`, `shared/` ו-`evals/` עומד בתקרת 200 השורות.
- [ ] אימות מניפסטים מעודכנים של `infra/k8s/` (`kustomize build` / `kubeconform`).
- [ ] עדכון `README.md`, `STATE.md` ו-Postman Collection לגרסת שלב 5.
