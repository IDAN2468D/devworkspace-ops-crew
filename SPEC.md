# SPEC — מפרט טכני וארכיטקטורה (שלב 5 — `devworkspace-ops-crew`)

## 1. מבנה קבצים ומודולים חדשים/מעודכנים

כלל קובצי ה-Python החדשים כפופים לתקרת **200 שורות קוד** (`AGENTS.md`), ומיושמים אך ורק תחת `services/`, `shared/`, `evals/` ו-`infra/`.

```
devworkspace-ops-crew/
├── shared/
│   ├── tracing.py                             # [NEW] OpenTelemetry Tracer + FastAPI/httpx/Kafka propagation
│   ├── rbac.py                                # [NEW] RBAC Roles (admin/developer/viewer) & TenantContext
│   └── schemas.py                             # [UPDATE] הוספת SSEEvent, RiskLevel, EditActionRequest, TenantScope
├── services/
│   ├── api_gateway/
│   │   ├── main.py                            # [UPDATE] Proxy ל-SSE (/ops/run/stream) + אכיפת RBAC ו-traceparent
│   │   └── sse_proxy.py                       # [NEW] Async StreamingResponse proxy ללא Buffering
│   ├── ops_agent_service/
│   │   ├── streaming.py                       # [NEW] מחולל אירועי SSE לשלבי הסוכנים והכלים
│   │   ├── semantic_cache.py                  # [NEW] Semantic Cache מבוסס Redis + Embeddings/Hash
│   │   ├── model_router.py                    # [NEW] Multi-Model Fallback + Retry/Backoff מול 429/Timeout
│   │   ├── ci_healer.py                       # [NEW] צרכן Kafka ל-webhook.github.received ואבחון כשלי CI
│   │   └── main.py                            # [UPDATE] חשיפת /ops/run/stream וחיבור Cache/Router/Healer
│   ├── hitl_service/
│   │   ├── policy_engine.py                   # [NEW] מנוע מדיניות סיכון דינמית (YAML/DB -> LOW/MEDIUM/HIGH)
│   │   ├── policies.yaml                      # [NEW] הגדרת חוקי סיכון ו-TTL לפי action_type
│   │   ├── rollback.py                        # [NEW] Compensating Actions (Undo לטיוטות ואירועי יומן)
│   │   └── main.py                            # [UPDATE] PATCH edit, POST undo, Idempotency-Key וניקוי TTL
│   ├── notification_service/
│   │   ├── multimodal.py                      # [NEW] טיפול בהודעות voice ו-photo מטלגרם (תמלול + אבחון)
│   │   └── main.py                            # [UPDATE] Live Progress (editMessageText) + Reply-to-Edit HITL
│   ├── rag_service/
│   │   └── sync_tracker.py                    # [NEW] מעקב SHA-256 ל-Incremental Sync ו-tenant_id metadata
│   └── search_service/
│       └── reranker.py                        # [NEW] Post-RRF Reranker + בניית Citations מדויקות
├── evals/
│   ├── llm_judge.py                           # [NEW] מנוע LLM-as-a-Judge (Faithfulness, Relevance, Tool Accuracy)
│   ├── history_store.py                       # [NEW] שמירת ריצות Evals וזיהוי Regression בין גרסאות
│   └── runner.py                              # [UPDATE] תמיכה ב---mode live ו---compare-baseline
├── infra/
│   ├── grafana/
│   │   └── provisioning/
│   │       ├── datasources/datasources.yml    # [NEW] חיבור אוטומטי ל-Prometheus ו-Tempo/Jaeger
│   │       ├── dashboards/dashboards.yml      # [NEW] טעינה אוטומטית של דשבורדים
│   │       └── dashboards/ops_crew_overview.json # [NEW] דשבורד מדדי סוכנים, עלויות, Guardrails, HITL ו-DLQ
│   ├── prometheus/
│   │   └── alert_rules.yml                    # [NEW] התראות עלות, חסימות Guardrails ו-ops.dlq
│   └── k8s/base/infra/
│       └── tracing.yaml                       # [NEW] מניפסט Jaeger / Grafana Tempo ל-K8s
└── .github/workflows/
    └── evals_nightly.yml                      # [NEW] ריצת Nightly של Hybrid LLM-as-a-Judge + דוח Regression
```

## 2. ארכיטקטורת זרימה מעודכנת (שלב 5)

```mermaid
flowchart LR
    CLIENT["Client / Telegram (Text, Voice, Photo)"] --> GW["api-gateway :8000<br/>RBAC • OTel Trace • SSE Proxy"]
    GW --> OPS["ops-agent-service :8004<br/>Semantic Cache • Model Router • SSE"]
    OPS --> SEARCH["search-service :8005<br/>Hybrid RRF + Reranker + Citations"]
    OPS --> HITL["hitl-service :8002<br/>Policy Engine • Edit • TTL • Undo"]
    KAFKA{{"Kafka<br/>webhook.github.received"}} --> HEALER["ci_healer.py<br/>Root Cause + PR Diff"]
    HEALER --> HITL
    HITL --> NOTIF["notification-service :8007<br/>Live Progress • Multimodal • Approve/Edit"]
    GW & OPS & HITL & SEARCH -. "OTLP Spans" .-> TEMPO["Tempo / Jaeger"]
    TEMPO --> GRAF["Grafana Provisioned Dashboards + Alerts"]
```

## 3. פירוט טכני לפי מודול

### 3.1 Real-Time SSE Streaming (`streaming.py`, `sse_proxy.py`)

- **נקודת קצה:** `POST /api/v1/ops/run/stream` (חשוף דרך `api-gateway` עם `X-Accel-Buffering: no` ו-`Cache-Control: no-cache`).
- **סכמת אירוע (`SSEEvent` ב-`Pydantic v2`):**

```python
class SSEEvent(BaseModel):
    event: Literal["agent_selected", "guardrail_check", "tool_call", "cache_hit", "hitl_enqueued", "token_delta", "final_answer", "error"]
    trace_id: str
    timestamp: datetime
    data: dict[str, Any]
```

- **אינטגרציה בטלגרם:** `notification-service` שולח הודעת פתיחה (`"⏳ מעבד משימה..."`) ומעדכן אותה באמצעות `editMessageText` (עם Throttling של לפחות `800ms` למניעת Rate Limit של Telegram API) בכל מעבר שלב.

### 3.2 Semantic Cache & Multi-Model Fallback (`semantic_cache.py`, `model_router.py`)

- **Semantic Cache (`Redis`):**
  - מפתח Cache כולל `tenant_id`, `agent_mode` ו-`normalized_prompt_hash` + חיפוש דמיון וקטורי (Cosine Similarity >= `0.94` ב-Redis/ChromaDB).
  - מופעל רק על שאילתות Read-Only (`SPEC`/`RAG`/סיכומים) עם `TTL` ברירת מחדל של `300s`; עוקף אוטומטית כל בקשה המכילה כוונת כתיבה או `bypass_cache: true`.
- **Model Fallback Router:**
  - שרשרת מודלים מוגדרת ב-`config.py` (למשל `OPS_PRIMARY_MODEL=gemini-3.5-flash-lite` → `OPS_FALLBACK_MODELS=gemini-2.5-flash`).
  - מעבר אוטומטי על שגיאות `429`, `503` או `TimeoutError` עם Exponential Backoff (מקסימום 2 ניסיונות למודל) וחשיפת מדד `agent_model_fallbacks_total` ב-Prometheus.

### 3.3 HITL v2: Policy Engine, Edit, TTL, Idempotency & Undo (`hitl_service/`)

- **Dynamic Risk Policy (`policy_engine.py` + `policies.yaml`):**
  - כל בקשה ב-`POST /api/v1/hitl/actions` מקבלת `risk_level: Literal["low", "medium", "high"]`.
  - `HIGH` (למשל `gmail_send` לדומיין חיצוני, `github_pr_review` על `main`): חוסם `auto_approve` לחלוטין ומחייב אישור אנושי מפורש.
  - `LOW` (למשל `gmail_draft` פנימי): מאפשר `auto_approve` אם הוגדר בפרופיל המשתמש.
- **חוזי API חדשים:**
  - `PATCH /api/v1/hitl/{action_id}` — עדכון `payload` לפעולה בסטטוס `pending` בלבד (שומר `revision_history` ל-Audit).
  - `POST /api/v1/hitl/{action_id}/undo` — מריץ פעולת פיצוי (`rollback.py`) עבור `executed` actions נתמכים (`gmail_draft` → מחיקת טיוטה, `calendar_event_create` → ביטול אירוע).
  - כותרת `Idempotency-Key` אופציונלית ב-`POST /api/v1/hitl/actions` וב-`/decide` (נשמרת ב-`hitl_db` למניעת ביצוע כפול).
  - שדה `expires_at` (ברירת מחדל `24h`): משימת רקע מסמנת פעולות שפג תוקפן כ-`expired` ומפרסמת `hitl.action.expired` ל-Kafka.

### 3.4 Telegram Multimodal (`notification_service/multimodal.py`)

- **Voice-to-Ops:** זיהוי שדה `message.voice` ב-`getUpdates`, הורדת קובץ `.ogg` דרך `getFile`, תמלול באמצעות מודל Gemini Audio (עם גיבוי `dry_run` בטסטים), ושליחת הטקסט המתומלל ל-`ops-agent-service` תוך ציון התמלול למשתמש.
- **Screenshot-to-Issue:** זיהוי `message.photo` (+ `caption`), חילוץ טקסט ושגיאות (Stack Trace / HTTP Status) מהתמונה, הצלבה מול `search_hybrid_specs`, והפקדת `github_issue` מובנה ב-`hitl-service` עם כפתורי `Approve / Edit / Reject`.

### 3.5 Event-Driven CI Self-Healing (`ops_agent_service/ci_healer.py`)

- מאזין ל-Topic הקיים `webhook.github.received` (מסנן `event_type == "workflow_run"` ו-`conclusion == "failure"`).
- מפעיל Workflow אסינכרוני: שליפת לוג הכשל (`GitHub MCP Read-Only`) + שליפת `PR Diff` + חיפוש `SPEC` רלוונטי ב-`search-service`.
- מפרסם אירוע `ci.diagnosis.ready` ל-Kafka → `notification-service` שולח לטלגרם תקציר `Root Cause` + הצעת Patch + כפתורי אישור לפתיחת `github_issue` או `github_pr_review`.

### 3.6 RAG v2: Reranking, Incremental Sync & Citations (`rag_service/`, `search_service/`)

- **Incremental Sync (`sync_tracker.py`):** שמירת `doc_id -> sha256_hash` ו-`version` לפני אינדוקס. אם ה-Hash זהה — דילוג עם החזרת `status: "unchanged"` (חוסך Embeddings וכפילויות).
- **Post-RRF Reranker (`reranker.py`):** מקבל את ה-Top-15 מ-`RRF` (`Elasticsearch + ChromaDB`), מדרג מחדש לפי התאמת מונחי מפתח/ציון סמנטי (או Cross-Encoder/LLM קל), ומחזיר Top-5 עם אובייקט `Citation(doc_id, title, chunk_index, score, snippet)`.

### 3.7 Hybrid Evals (`evals/llm_judge.py`, `evals/history_store.py`)

- **`--mode deterministic` (קיים):** נשאר ב-`ci.yml` בכל Push/PR בעלות `$0`.
- **`--mode live` (חדש):** מריץ את הדאטאסטים מול `OpsSupervisor` החי, שופט כל תשובה דרך `LLM-as-a-Judge` (`faithfulness`, `tool_accuracy`, `answer_relevance`, `hallucination_free` בסקאלה `0.0–1.0`), שומר תוצאה ב-`evals/history/runs.jsonl`, ומתריע ב-`evals_nightly.yml` אם יש ירידה של מעל `5%` לעומת הריצה הקודמת (`--compare-baseline`).

### 3.8 OpenTelemetry Tracing & Grafana Provisioning (`shared/tracing.py`, `infra/`)

- **Tracing:** `init_tracing(app, service_name)` ב-`shared/tracing.py` המחבר `FastAPIInstrumentor`, `HTTPXClientInstrumentor` והזרקת `traceparent` ל-Headers של הודעות Kafka. ייצוא ב-`OTLP/HTTP` ל-`Tempo` (או `ConsoleSpanExporter` כשה-Endpoint לא מוגדר).
- **Grafana Provisioning:** קובץ `ops_crew_overview.json` עם פאנלים מוכנים עבור: Request Rate & Latency (p95), `agent_tokens_total` & `agent_cost_usd_total`, `guardrail_blocks_total`, `hitl_pending_count`, `semantic_cache_hit_ratio`, ו-`ops.dlq` depth.
- **Prometheus Alerts (`alert_rules.yml`):** התראות `HighDailyLLMCost`, `DLQMessagesDetected`, ו-`GuardrailSpike`.

### 3.9 Multi-Tenant & RBAC (`shared/rbac.py`, `auth-service`, `api-gateway`)

- **JWT Claims:** הרחבת ה-Payload של הטוקן לשדות `role: Literal["admin", "developer", "viewer"]` ו-`tenant_id: str` (ברירת מחדל `"default"` לתאימות לאחור מלאה).
- **אכיפת הרשאות:**
  - `viewer`: קריאה בלבד (`/search`, `/rag/search`, `/hitl/pending`, `/health`).
  - `developer`: הרצת סוכנים (`/ops/run*`), הפקדת HITL, וניהול משימות אישיות.
  - `admin`: אישור פעולות `HIGH`, עריכת `policies.yaml`, ניהול משתמשים ו-`mcp-server-service` מלא.
- **בידוד נתונים:** הוספת עמודת `tenant_id` (עם Default `"default"`) לטבלאות `pending_actions` ו-`scheduled_jobs`, וסינון `where={"tenant_id": tenant_id}` ב-`ChromaDB` ו-`Elasticsearch`.

## 4. מדדי Prometheus ואירועי Kafka חדשים

- **מדדי Prometheus חדשים:** `semantic_cache_hits_total`, `semantic_cache_misses_total`, `agent_model_fallbacks_total`, `hitl_actions_expired_total`, `hitl_actions_undone_total`, `ci_healer_diagnoses_total`.
- **אירועי Kafka חדשים:** `hitl.action.expired`, `hitl.action.undone`, `ci.diagnosis.ready`.
