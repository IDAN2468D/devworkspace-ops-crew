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

---

# SPEC — מפרט טכני וארכיטקטורה: `audit-service` + MongoDB (שלב 6)

## 1. מבנה קבצים ומודולים חדשים/מעודכנים (שלב 6)

כל קובצי ה-Python החדשים כפופים לתקרת **200 שורות קוד** (`AGENTS.md`) ומיושמים אך ורק תחת `services/`, `shared/`, `tests/` ו-`infra/`.

```text
devworkspace-ops-crew/
├── shared/
│   └── schemas.py                                 # [UPDATE] הוספת AuditEventRecord, AgentRunTrace, AuditAnalyticsSummary, ReplayRequest, ReplayResult
├── services/
│   ├── api_gateway/
│   │   └── main.py                                # [UPDATE] ניתוב /api/v1/audit/* ל-audit-service + אכיפת RBAC (admin/developer)
│   └── audit_service/                             # [NEW] מיקרוסרוויס #10 (פורט 8009)
│       ├── __init__.py
│       ├── Dockerfile
│       ├── requirements.txt                       # fastapi, uvicorn, motor, pydantic, httpx, aiokafka
│       ├── config.py                              # הגדרות MONGO_URI, MONGO_DB_NAME, OPS_AGENT_SERVICE_URL, KAFKA_ENABLED
│       ├── mongo_store.py                         # Motor async CRUD + אינדקסים + Aggregation Pipelines + In-Memory Fallback
│       ├── replay.py                              # לוגיקת Time-Travel Replay + השוואת Diff + ייצוא ל-Eval JSONL
│       └── main.py                                # FastAPI app, צרכן Kafka על ALL_TOPICS, OTel, Prometheus /metrics ו-REST API
├── infra/
│   ├── k8s/base/
│   │   ├── configmap.yaml                         # [UPDATE] הוספת AUDIT_SERVICE_URL ו-MONGO_URI
│   │   ├── kustomization.yaml                     # [UPDATE] הוספת infra/mongodb.yaml ו-services/audit-service.yaml
│   │   ├── infra/mongodb.yaml                     # [NEW] StatefulSet + Service ל-MongoDB 7
│   │   └── services/audit-service.yaml            # [NEW] Deployment + Service ל-audit-service
│   └── prometheus/
│       └── prometheus.yml                         # [UPDATE] הוספת scrape job עבור audit-service:8009
├── postman/collections/devworkspace-ops-crew/
│   └── 11 - ביקורת ושחזור ריצות (Audit & Replay)/ # [NEW] תיקייה 11 באוסף ה-Postman
├── tests/
│   └── test_audit_service.py                      # [NEW] טסטים יחידתיים ואינטגרטיביים (In-Memory Fallback + RBAC + Replay)
└── docker-compose.yml                             # [UPDATE] הוספת mongodb:7 (27017) ו-audit-service (8009)
```

## 2. ארכיטקטורת זרימה (Event-Driven Audit & Replay)

```mermaid
flowchart LR
    CLIENT["Admin / Developer<br/>Postman / API"] --> GW["api-gateway :8000<br/>JWT • RBAC • OTel"]
    GW -->|/api/v1/audit/*| AUDIT["audit-service :8009<br/>Motor • Aggregations • Replay"]

    KAFKA{{"Apache Kafka KRaft<br/>ALL_TOPICS"}} -->|Passive Consumer| AUDIT
    AUDIT --> MONGO[("MongoDB 7 :27017<br/>domain_events • agent_runs")]

    AUDIT -->|POST /api/v1/ops/run<br/>dry_run / live| OPS["ops-agent-service :8004"]
    AUDIT -. "OTLP Spans + /metrics" .-> OBS["Tempo & Prometheus"]
```

## 3. סכמות נתונים ואינדקסים ב-MongoDB

### 3.1 אוסף `domain_events`
שומר כל אירוע שמגיע מ-Kafka (`ALL_TOPICS`):
```json
{
  "event_id": "evt_01J...",
  "topic": "hitl.action.decided",
  "event_type": "hitl.action.decided",
  "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736",
  "tenant_id": "default",
  "source_service": "hitl-service",
  "payload": { "action_id": "act_123", "status": "approved" },
  "timestamp": "2026-12-01T20:15:00Z"
}
```
- **אינדקסים:**
  - Compound Index: `(tenant_id: 1, timestamp: -1)`
  - Index: `trace_id: 1`
  - Index: `(tenant_id: 1, event_type: 1)`

### 3.2 אוסף `agent_runs`
שומר תמונת מצב (Snapshot) מלאה של ריצת סוכן לצורך תחקור ו-Replay:
```json
{
  "run_id": "run_01J...",
  "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736",
  "tenant_id": "default",
  "session_id": "default",
  "agent_name": "OpsSupervisor",
  "prompt": "הכן בריף בוקר מהמיילים ו-GitHub",
  "output": "סיכום בוקר...",
  "tool_calls": ["fetch_unread_emails_mock", "list_open_github_items_mock"],
  "guardrail_blocked": false,
  "cost_usd": 0.0042,
  "latency_ms": 1240.5,
  "status": "completed",
  "created_at": "2026-12-01T20:14:58Z"
}
```
- **אינדקסים:** `run_id` (Unique), `(tenant_id: 1, created_at: -1)`, `agent_name: 1`.

## 4. חוזי API (`audit-service` — נחשף דרך `api-gateway`)

| Method | Path | הרשאות RBAC | תיאור |
| :---: | :--- | :---: | :--- |
| `GET` | `/health` | ציבורי | בדיקת תקינות + מצב חיבור (`mongodb` או `in_memory`) וסטטוס Kafka |
| `GET` | `/metrics` | פנימי | מדדי Prometheus (`audit_events_ingested_total`, `audit_replays_total`) |
| `GET` | `/api/v1/audit/traces` | `admin`, `developer` | חיפוש וסינון אירועים/ריצות (`tenant_id`, `event_type`, `agent_name`, `status`, `limit`) |
| `GET` | `/api/v1/audit/traces/{trace_id}` | `admin`, `developer` | שליפת ציר זמן מאוחד של כל אירועי Kafka וריצת הסוכן עבור `trace_id` |
| `GET` | `/api/v1/audit/analytics/summary` | `admin`, `developer` | דוח Aggregation Pipeline: עלויות לפי סוכן, שיעור אישורי HITL, שגיאות וזמני תגובה |
| `POST` | `/api/v1/audit/replay/{run_id}` | `admin`, `developer` | שחזור ריצה היסטורית (`mode: "dry_run" \| "live"`, `override_prompt?`) והחזרת Diff |
| `POST` | `/api/v1/audit/traces/{run_id}/export-eval` | `admin`, `developer` | הפקת אובייקט JSONL מוכן להוספה ל-`evals/datasets/` |

## 5. פירוט טכני של המודולים (עד 200 שורות לכל קובץ)

- **`config.py`:** קריאת `MONGO_URI` (ברירת מחדל `mongodb://mongodb:27017`), `MONGO_ENABLED` (`false` בטסטים -> In-Memory Fallback), `MONGO_DB_NAME=devworkspace_audit`, `OPS_AGENT_SERVICE_URL`.
- **`mongo_store.py`:**
  - מחלקת `AuditMongoStore` עם Motor (`AsyncIOMotorClient`) ו-`InMemoryAuditStore` בעלי ממשק זהה.
  - מימוש `get_analytics_summary(tenant_id)` באמצעות Aggregation Pipeline (`$match` לפי `tenant_id`, `$group` לפי `agent_name`/`status`, `$sort`).
- **`replay.py`:**
  - שליפת `agent_run` לפי `run_id` ואימות `tenant_id`.
  - במצב `dry_run`: הרצה בטוחה ללא פעולות כתיבה והחזרת השוואת שורות (`difflib.unified_diff`) בין `original_output` ל-`replayed_output`.
  - במצב `live`: שליחת `POST` אל `ops-agent-service` (`/api/v1/ops/run`) עם `auto_approve=False` ושרשור `X-Correlation-ID` ו-`traceparent`.
- **`main.py`:**
  - `lifespan` המפעיל חיבור ל-MongoDB וצרכן Kafka ברקע על `ALL_TOPICS` (כולל סינון שגיאות ו-DLQ safe handling).
  - חיבור `register_observability`, `register_error_handlers` ו-`init_tracing` מתוך `shared/`.

---

# SPEC — מפרט טכני וארכיטקטורה: Unified MCP Gateway (שלב 5.5)

## 1. מבנה מודולים (Module Decomposition — <200 LOC Rule)

כל מודול חדש תחת `services/mcp_server_service/` ו-`services/ops_agent_service/` נשמר מתחת ל-200 שורות קוד (`AGENTS.md`):

```text
services/mcp_server_service/
├── config.py           # הגדרות URLs (ops_agent, hitl, rag, search, scheduler)
├── server.py           # FastAPI App, JSON-RPC 2.0 Router, REST Endpoints, Prometheus Metrics
├── prompts.py          # [NEW] PROMPT_REGISTRY + handlers ל-prompts/list ו-prompts/get
├── resources.py        # [NEW] 3 Static Resources + 3 Dynamic URI Templates + compiled regex matcher
├── tools_ops.py        # [NEW] invoke_ops_crew, hitl_manage_action, search_dlq_events
├── tools_dev.py        # [NEW] index_spec_document, run_evals_suite
└── tools_registry.py   # [NEW] איחוד 6 הכלים הקיימים + 5 החדשים ל-TOOL_REGISTRY אחיד
services/ops_agent_service/
├── mcp_client.py       # [NEW] UnifiedMCPClient (JSON-RPC 2.0 over httpx + OTel/Tenant propagation)
└── tools.py            # [UPDATE] ניתוב search_hybrid_specs ו-index_doc_to_rag דרך UnifiedMCPClient עם Fallback
shared/
└── rbac.py             # [UPDATE] check_mcp_resource_permission(role, uri) + שמירת _VIEWER_ALLOWED_MCP_TOOLS
```

## 2. ארכיטקטורת זרימה (Unified MCP Gateway)

```mermaid
flowchart LR
    IDE["Cursor / Claude Code"] --> GW["api-gateway :8000<br/>JWT • RBAC • Rate Limit"]
    OPS["ops-agent-service :8004<br/>UnifiedMCPClient"] --> MCPSRV["mcp-server-service :8008<br/>JSON-RPC 2.0 • Prompts • Dynamic Resources • 11 Tools"]
    GW --> MCPSRV
    MCPSRV --> SEARCH["search-service :8005"]
    MCPSRV --> HITL["hitl-service :8002"]
    MCPSRV --> RAG["rag-service :8003"]
    MCPSRV --> OPS
```

## 3. חוזה פרוטוקול JSON-RPC 2.0, משאבים דינמיים וכלים חדשים

- **נקודות קצה:** `POST /mcp`, `POST /api/v1/mcp-server/rpc`, `GET /api/v1/mcp-server/prompts`, ו-`POST /api/v1/mcp-server/tools/{tool_name}`.
- **Prompts (`prompts/list`, `prompts/get`):** `spec_compliance_review`, `incident_triage`, `morning_ops_brief`.
- **Dynamic Resource Templates (`resources/templates/list`, `resources/read`):**
  - `workspace://specs/{doc_id}` (`viewer+`) → `search-service` / `rag-service`
  - `workspace://hitl/{action_id}` (`viewer+`) → `hitl-service`
  - `workspace://events/topic/{topic}` (`developer+`) → `search-service`
- **5 כלי MCP חדשים:**
  - `invoke_ops_crew` (`developer`, `admin`): מפעיל `POST {ops_agent_service_url}/api/v1/ops/run` עם כותרת `X-MCP-Origin: mcp-server-service` למניעת רקורסיה.
  - `hitl_manage_action` (`developer`, `admin`; `undo` דורש `admin` בלבד): מנתב `approve`/`reject` → `/decide`, `edit` → `PATCH /api/v1/hitl/{action_id}`, `undo` → `POST /api/v1/hitl/{action_id}/undo`.
  - `search_dlq_events` (`developer`, `admin`): `GET {search_service_url}/api/v1/search/events?topic=ops.dlq`.
  - `index_spec_document` (`developer`, `admin`): `POST {rag_service_url}/api/v1/rag/ingest`.
  - `run_evals_suite` (`developer`, `admin`): הרצה אסינכרונית (`asyncio.to_thread`) של `evals.runner.run_evals(mode="deterministic")`.

## 4. ניטור ומדדי Prometheus & Grafana (Phase 5.5)

- `mcp_tool_latency_seconds` — כולל תווית `caller="ops-agent|external"`.
- `mcp_resource_reads_total{template, status}` — קריאות למשאבים סטטיים ודינמיים.
- `mcp_prompt_requests_total{prompt_name, status}` — בקשות לפרומפטים מובנים.
- פאנלים ייעודיים נוספו לדשבורד `infra/grafana/provisioning/dashboards/ops_crew_overview.json`.
