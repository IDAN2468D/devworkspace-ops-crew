# STATE — מצב פרויקט נוכחי (`devworkspace-ops-crew`)

- **ענף פעיל:** `fix/telegram-hitl-approval-and-readme`
- **תאריך עדכון אחרון:** `2026-11-30`
- **סטטוס כללי:** ✅ כל שלבי הפיתוח (שלב 0 עד שלב 5 + תיקון לולאת אישורי Telegram HITL ועדכון README) הושלמו ואומתו בהצלחה (`132 passed`, `30/30 evals`, `ruff clean`, `docker compose` + `kustomize` תקינים)!

## מיפוי שימושים בתיקיית `app/` (מונולית מורשת)
| קובץ תלוי | שימוש ב-`app/` | סטטוס |
| :--- | :--- | :--- |
| `Dockerfile` (שורש) | `uvicorn app.main:app` | מורשה — ייצור רץ מ-`services/*/Dockerfile` ב-`docker-compose.yml` וב-`infra/k8s/` |
| `tests/conftest.py` | Fixtures ל-`app.{auth,db,hitl,main,rag,tools}` | נשמר לתאימות לאחור (NFR) עם `USE_REAL_MCP=false` מבודד |
| `tests/test_api.py`, `tests/test_auth.py`, `tests/test_hitl.py`, `tests/test_rag.py` | בדיקות מונולית קיימות | עוברות 100% ללא שבירה |
| 14 קובצי בדיקות המיקרוסרוויסים (`tests/test_*.py`) | בדיקות `services/`, `shared/` ו-`evals/` | מקור האמת המרכזי |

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
