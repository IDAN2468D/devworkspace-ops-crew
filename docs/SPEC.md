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
  - שרשרת מודלים מוגדרת ב-`config.py` (למשל `OPS_PRIMARY_MODEL=gemini-3.5-flash-lite` → `OPS_FALLBACK_MODELS=gemini-3.5-flash`).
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

---

# SPEC — שדרוג ארכיטקטוני v2.0 (Phases 1–5 — `devworkspace-ops-crew`)

## 1. פירוק חוב טכני, מודולריות, Alembic וביקורת `app/` (Phase 1)

- **ביקורת תיקיית `app/` המורשת (Phase 1.1):**
  - בוצע חיפוש מקיף (`git grep`) בכלל `services/` ו-`tests/`: נמצאו **0 הפניות** ב-`services/`, ו-**10 הפניות** ב-`tests/` (`tests/conftest.py` שורות 14–19, `tests/test_auth.py`, `tests/test_hitl.py`, `tests/test_rag.py`) + `Dockerfile` השורשי.
  - בהתאם לכלל 4 ב-`AGENTS.md`, תיקיית `app/` **נשמרה ללא מחיקה** כדי לשמור על 100% תאימות לאחור של 4 קובצי הבדיקות המורשים, ללא הוספת פיצ'רים חדשים ל-`app/`.
- **פירוק קבצים מנופחים (Phase 1.2–1.3):**
  - `services/notification_service/`: `main.py` רזה (`102` שורות) + `routers/{alerts,telegram,slack}.py` + `services/{dispatcher,command_router,telegram_client,telegram_commands}.py`.
  - `services/ops_agent_service/tools/`: חבילה מודולרית במקום `tools.py` המונוליתי — `{__init__,registry,github,workspace,infra}.py` (כל קובץ <=200 שורות) עם תאימות מלאה לייצואים ול-monkeypatches קיימים.
  - `services/scheduler_service/`: פיצול ל-`schemas.py`, `routers/jobs.py`, `services/{store,runner}.py` ו-`main.py` רזה.
  - `services/hitl_service/`: פיצול ל-`schemas.py`, `routers/{actions,lifecycle,helpers}.py` ו-`executors/{gmail,google_workspace,drive_pdf,github,preview}.py`.
- **מיגרציות PostgreSQL עם Alembic (Phase 1.4):**
  - הוספת `alembic.ini` ותיקיית `alembic/` (`env.py`, `versions/001_initial_schema.py`, וב-`hitl_service` גם `002_hitl_v2_fields.py`) לשירותים `auth_service`, `hitl_service` ו-`scheduler_service`, כולל הרצת `alembic upgrade head` ב-Dockerfiles וב-`initContainers` במניפסטים של Kubernetes (`infra/k8s/base/services/`).

## 2. Hybrid RAG v2 ו-Event-Driven Semantic Cache Invalidation (Phase 2)

- **ניקוי דינמי של Semantic Cache:**
  - `services/rag_service/{sync_tracker,main}.py`: מעקב `old_hash` ו-`delete_record()`, ופרסום אירוע `DOCUMENT_UPDATED` ל-Topic החדש `rag.documents.updated` (`TOPIC_RAG_DOCUMENTS_UPDATED` ב-`shared/events.py`) עם `doc_id`, `old_hash`, `new_hash`, `timestamp` ו-`traceparent`.
  - `services/ops_agent_service/semantic_cache.py`: שמירת `source_ids`/`doc_hashes`, אינדקס הפוך ב-Redis (`cache:doc_deps:{doc_id}`), מחיקה אטומית ב-`PIPELINE` דרך צרכן Kafka אסינכרוני, ומדד `semantic_cache_invalidations_total{reason="doc_updated"}`.
- **Parent-Child Chunking (`services/rag_service/{chunker,store}.py`):**
  - פיצול מסמכי Markdown לפי היררכיית `H1`/`H2`/`H3` וקוד Python לפי `AST`; אינדוקס **Child Chunks** (250–400 טוקנים) והחזרת **Parent Chunks** (עד 1,500 טוקנים) ללא כפילויות.
- **Query Rewriting ו-CRAG (`services/search_service/{query_rewriter,reranker,main}.py`, `ops_agent_service/agents.py`):**
  - שכתוב שאילתות שיחתיות לפני `RRF` (ניקוי מילות קישור, הרחבת מונחים וחילוץ פילטרים `service_name`/`date_range`).
  - ספי ביטחון `CRAG_HIGH_THRESHOLD = 0.72` ו-`CRAG_LOW_THRESHOLD = 0.40`; כאשר הציון `< 0.40` מוחזרים `confidence: "low"` ו-`fallback_recommended: true`, ו-`agents.py` מפעיל Fallback לכלי MCP חיים (`search_hybrid_specs` + alias `search_hybrid_specs_crag`).

## 3. אבטחת סוכנים, חוסן מודלים ושער HITL v2 (Phase 3)

- **Indirect Prompt Injection & Tool RBAC (`guardrails.py`, `webhooks.py`, `shared/rbac.py`, `tools/`):**
  - עטיפת קלטים חיצוניים (Gmail Pub/Sub, GitHub PRs, תוצאות RAG) בתגיות `<untrusted_data source="...">...</untrusted_data>` + כלל מערכת קשיח (`UNTRUSTED_DATA_SYSTEM_RULE`) וזיהוי הזרקות עקיפות (`check_untrusted_data`, `audit_hook`).
  - אכיפת `check_tool_rbac(role, tool_name, trigger_source, hitl_approved)` ואימות Pydantic קשיח לפני כל קריאת כלי.
- **Circuit Breaker ודחיסת הקשר (`model_router.py`, `context_manager.py`):**
  - Circuit Breaker פר-מודל (3 כשלי `429`/`5xx`/`Timeout` בתוך `60s` → מעבר ל-Fallback למשך `120s` + מדד `agent_model_circuit_open_total`) וניתוב לפי מורכבות (`TaskComplexity`).
  - `compress_tool_output()`: דחיסה חכמה לפלטי כלים מעל 2,000 טוקנים תוך שימור שגיאות, Stack Traces ו-15 השורות האחרונות.
- **HITL v2 (`hitl_service/`):**
  - רמות סיכון `LOW`/`MEDIUM`/`HIGH`/`CRITICAL`, `ttl_seconds` ברירת מחדל `1800s`, `auto_approve` ל-`LOW` לפי Learned Preferences, `dry_run_preview` מובנה בכרטיסי Telegram/Slack, אילוץ `UNIQUE (tenant_id, idempotency_key)` ב-DB, ואימות `verify_rollback_ready` לפני פעולות `HIGH`/`CRITICAL`.

## 4. לולאת Evals סגורה, Counterfactual Replay ו-CI Gate (Phase 4)

- **Counterfactual Replay (`services/audit_service/{counterfactual,replay,main}.py`):**
  - נקודת קצה `POST /audit/replay/compare` (ו-`POST /api/v1/audit/replay/compare`) המקבלת `trace_id`, `override_model`, `override_prompt_version`, `override_reranker`, מריצה מחדש ומחשבת השוואה מול `evals/llm_judge.py` (Latency, Token Cost, Groundedness Score ו-Deltas).
- **הפיכת כשלים לדאטאסט (`services/audit_service/{mongo_store,main}.py`):**
  - תיוג אוטומטי (`eval_candidate: true`) לריצות שנדחו ב-HITL או נחסמו ב-Guardrails, וחשיפת `GET /api/v1/audit/eval-candidates` ו-`POST /api/v1/audit/eval-candidates/export` לייצוא JSONL ישיר ואידמפוטנטי אל `evals/datasets/`.
- **CI Quality Gate (`evals/runner.py`, `.github/workflows/ci.yml`):**
  - תמיכה ב-`--smoke` (15 מקרי ליבה מ-`rag_groundedness`, `tool_selection`, `guardrails_redteam`) וב-`--min-pass-rate 0.85`, ו-Job ייעודי `pr-smoke-evals` החוסם Merge בירידה מתחת ל-`0.85`.

## 5. Debouncing, סטרימינג קולי ו-AI Observability (Phase 5)

- **Notification Debouncing (`services/notification_service/{debouncer,channels}.py`):** איגוד התראות חוזרות בחלון `60s` ב-Redis (עם `in-memory fallback`).
- **סטרימינג קולי ואווטאר ברמת משפט (`sse_proxy.py`, `voice_reply.py`, `simli_avatar.py`):** `SentenceStreamBuffer` + `event: sentence` בחיבור ל-`stream_tts_sentences` ו-`SimliAvatarStreamer`.
- **End-to-End `traceparent` ודשבורד AI (`shared/events.py`, `mcp_client.py`, `infra/grafana/`, `infra/prometheus/`):**
  - הזרקה וחילוץ של W3C `traceparent` ב-Headers של הודעות Kafka וב-HTTP Headers + שדה `meta.traceparent` ב-JSON-RPC ל-`mcp_server_service`.
  - פאנלים (11–14) ב-`ops_crew_overview.json` והתראות ב-`alert_rules.yml` (`HighTTFTP95`, `LowSemanticCacheHitRatio`, `HighTokenCostByModel`, `HighDLQQueueSize`, `HighHITLRejectionRate`).

---

# SPEC — שלב 7: Autonomous Engineering & Ops Platform (`devworkspace-ops-crew`)

פירוט מלא: [SPEC_PHASE7.md](SPEC_PHASE7.md). כלל מודולי ה-Python החדשים עומדים בתקרת **<=200 שורות קוד** (`AGENTS.md`) עם `In-Memory Fallback` מלא וללא שינויים ב-`app/`.

## 1. חוזים ואירועים (`shared/`)
- **`shared/schemas_phase7.py`:** מודלי Pydantic v2: `IncidentDiagnosis`, `SecurityFindingVerdict`, `FinOpsAnomalyReport`, `LearnedInsight`, `A2ATaskState`, `BiTemporalEdge`, לצד `A2ATaskCreateRequest`, `A2AAgentCard`, `GraphNeighborsResponse`, `AlertmanagerWebhookPayload`, `SpecDriftReport`, `ReleaseReadinessReport`, `MeetingIntelSummary`.
- **`shared/events.py`:** הוספת 5 נושאי Kafka ל-`ALL_TOPICS` (18 סה"כ): `sre.incident.diagnosed`, `security.cve.verified`, `finops.anomaly.detected`, `spec.drift.detected`, `a2a.task.updated`.
- **`shared/rbac.py`:** הרחבת הרשאות ל-6 כלי ה-MCP החדשים (קריאה מותרת גם ל-`viewer`) וחסימת 6 פעולות ה-HITL החדשות מ-Webhooks ללא אישור HITL.

## 2. סוכנים, זיכרון, עמידות ו-Knowledge Graph (`services/ops_agent_service/`)
- **`output_budget.py`:** תקרת `OUTPUT_BUDGET_CHARS=4000` (שמירת `ERROR`/`WARN` + 20 שורות ראשונות/אחרונות + מטא-דאטה).
- **`learned_memory.py`:** שכבת `Agno Learned Memory` ב-ChromaDB (`learned_ops_memory`, מבודדת `tenant_id`) עם שער HITL `save_learning`.
- **`durable_runner.py`:** `DBOS Transact` על PostgreSQL (`dbos` schema) + `InMemoryDurableRunner` לשחזור מקריסה עם `0%` ביצוע כפול.
- **`knowledge_graph.py`:** `BiTemporalKnowledgeGraph` עם `add_edge`, `expire_edge`, `get_neighbors(entity, as_of)` ו-`GET /api/v1/ops/graph/neighbors`.
- **`agents_sre.py`, `agents_security.py`, `agents_governance.py`, `agents.py`:** 7 סוכני שלב 7 (`IncidentSREAgent`, `AppSecTriageAgent`, `FalsifierAgent`, `FinOpsTokenGuardianAgent`, `SpecDriftAndDocsAgent`, `ReleaseCaptainAgent`, `MeetingIntelAgent`) + תמיכה ב-Agno 2.5+ `mode="route"` / `mode="tasks"`.

## 3. MCP Gateway (17 כלים), A2A v1.0.1, HITL, Scheduler & Observability
- **`services/mcp_server_service/{tools_sre,tools_security,tools_registry}.py`:** 6 כלי MCP חדשים (`query_prometheus_instant`, `query_tempo_traces`, `check_service_graph`, `scan_dependencies_osv`, `check_ingress_reachability`, `verify_spec_drift`) — סה"כ **17 כלי MCP**.
- **`services/api_gateway/{a2a_router,webhooks,main}.py`:** `GET /.well-known/agent-card.json` (חתום JWS), `POST/GET /api/v1/a2a/tasks` (JSON + SSE + מיפוי HITL ל-`input-required`), ו-`POST /api/v1/webhooks/alertmanager`.
- **`services/hitl_service/{policies.yaml,handlers_phase7.py,handlers.py}`:** 6 פעולות HITL חדשות (`save_learning`, `sre_deployment_rollback`, `security_cve_patch_pr`, `finops_router_policy_update`, `docs_drift_pr`, `release_publish_tag`).
- **`services/scheduler_service/{operator_jobs,operator_handlers}.py`:** 5 משימות פרואקטיביות (`operator_sweep_15m`, `pre_meeting_dossier`, `weekly_dlq_postmortem`, `daily_cve_sweep`, `post_deploy_canary`).
- **Observability, Postman & Evals:** פאנלים 15–20 ב-`ops_crew_overview.json`, 6 כללי התראה ב-`alert_rules.yml`, משתני סביבה (`DBOS_ENABLED`, `A2A_ENABLED`, `LEARNED_MEMORY_ENABLED`, `OUTPUT_BUDGET_CHARS`), תיקייה `12 - סוכנים אוטונומיים ו-A2A (Phase 7)` ב-Postman ו-**40 תרחישי Evals** דטרמיניסטיים.

---

# SPEC — שלב 8: Personal, Business & Lifestyle Ops + WhatsApp Cloud API (`devworkspace-ops-crew`)

כלל מודולי ה-Python החדשים עומדים בתקרת **<=200 שורות קוד** (`AGENTS.md`) עם `In-Memory Fallback` מלא וללא שינויים בתיקיית `app/` המורשת.

## 1. חוזים ואירועים (`shared/`)
- **`shared/schemas_phase8.py`:** מודלי Pydantic v2: `MorningBriefSection`, `MorningBriefReport`, `ReceiptAuditRecord`, `LeadFollowUpItem`, `ResearchDossier`, `StayOptionComparison`, `SmartHomeActionProposal` ומודלי Webhook של WhatsApp Cloud API.
- **`shared/events.py`:** הוספת 4 נושאי Kafka חדשים ל-`ALL_TOPICS` (22 סה"כ): `lifeops.brief.ready`, `finance.receipt.flagged`, `crm.followup.due`, `commute.alert.ready`.

## 2. ערוץ WhatsApp Cloud API (`notification_service` + `api_gateway`)
- **`services/notification_service/services/whatsapp_client.py`:** שליחת טקסט, אודיו, Interactive Buttons (`hitl_approve:<action_id>`, `hitl_reject:<action_id>`) ו-Message Templates ב-Meta Graph API, עם מעקב חלון 24 שעות ב-Redis (`wa:last_inbound:{phone}`, `TTL=86400`) ו-`In-Memory Mock` לבדיקות.
- **`services/notification_service/routers/whatsapp.py` + `services/api_gateway/webhooks.py`:** חשיפת `GET/POST /api/v1/webhooks/whatsapp` עם אימות `hub.challenge`, אימות חתימת `HMAC-SHA256` (`X-Hub-Signature-256`), Allowlist מספרי טלפון (`WHATSAPP_ALLOWED_NUMBERS`), העברת קול/תמונות ל-`multimodal.py` ולחיצות כפתורי `HITL v2` ל-`hitl-service`.

## 3. 18 חיבורי MCP (Read-Only Allowlists) ו-13 סוכנים חדשים (`ops_agent_service`)
- **`mcp_connectors_lifeops.py` (9 ליבה):** `Notion`, `monday.com`, `Todoist`, `Slack`, `WhatsApp`, `Stripe`, `Firecrawl`, `YouTube Transcript`, `Home Assistant` — כולם ב-`include_tools` לקריאה בלבד.
- **`mcp_connectors_lifestyle.py` (9 הרחבה):** `Canva`, `HubSpot`, `Zapier / Make`, `Airtable`, `Google Maps`, `Airbnb`, `Weather`, `Spotify`, `Obsidian` — כולם ב-`include_tools` לקריאה בלבד.
- **13 סוכנים ב-4 מודולים (סה"כ 27 סוכנים בצוות `OpsSupervisor` במצב `route`):**
  - `agents_personal.py`: `ExecutiveChiefOfStaffAgent`, `KnowledgeAndStudyCoachAgent`, `TravelAndErrandsAgent`, `SmartHomeRoutineAgent`.
  - `agents_business.py`: `FinanceAndInvoicesAgent`, `CRMAndFollowUpAgent`, `DeepResearchAndMarketAgent`.
  - `agents_creative_sales.py`: `CreativeAndBrandStudioAgent`, `SalesAndPipelineAgent`, `WorkflowBridgeAgent`.
  - `agents_lifestyle.py`: `LocalConciergeAndCommuteAgent`, `VacationAndStayPlannerAgent`, `FocusAndMoodEnvironmentAgent`.
- **אבטחה ותקצוב:** בידוד `<untrusted_data>` דרך `guardrails.py` לכל פלט מ-`WhatsApp`, `Slack`, `Firecrawl` ו-`Zapier`, והגבלת תמלולי YouTube ודפי Firecrawl/Airbnb דרך `output_budget.py` (`4,000` תווים).

## 4. מדיניות HITL (16 פעולות), Scheduler (4 Cron), MCP Gateway (21 כלים), Postman (13) ו-Evals (55)
- **`services/hitl_service/{policies.yaml,handlers_phase8.py,handlers.py}`:** 16 מדיניות כתיבה חדשות:
  - `LOW` (`allow_auto_approve: true`): `notion_page_create`, `obsidian_note_create`, `todoist_task_create`, `airtable_record_create`, `canva_export_design`, `spotify_playback_control`, `ha_scene_safe`.
  - `MEDIUM`: `monday_item_update`, `hubspot_task_create`, `canva_design_edit`, ו-`slack_post_message` (`allow_auto_approve: false`).
  - `HIGH` (`allow_auto_approve: false`): `whatsapp_send_message`, `ha_sensitive_action`, `zapier_trigger_action`.
  - `CRITICAL` (`allow_auto_approve: false`): `stripe_create_refund`, `stripe_cancel_subscription`.
- **`services/scheduler_service/lifeops_jobs.py`:** 4 עבודות Cron פרואקטיביות (תדריך בוקר `08:00`, ביקורת קבלות שבועית, סריקת Follow-Up דו-שבועית ובדיקת ניווט `60m` לפני פגישה פיזית).
- **`services/mcp_server_service/{tools_lifeops.py,tools_registry.py}`:** 4 כלי Gateway חדשים (`morning_brief_digest`, `receipt_audit_summary`, `lead_followup_scan`, `commute_weather_check`) — סה"כ **21 כלי MCP** תחת RBAC.
- **Evals & Postman:** הרחבת `evals/datasets/` ל-**55 תרחישי Evals דטרמיניסטיים** (`100%` מעבר ב-`--strict`) והוספת תיקייה `13 - Life-Ops וערוץ WhatsApp (Phase 8)` לאוסף ה-Postman (`66` בקשות).

## 5. שדרוג Phase 8.6 — Tomorrow.io MCP App (Weather Intelligence)
- **מחבר MCP (`ops_agent_service/config.py`, `mcp_connectors_lifestyle.py`):**
  - הוספת `mcp_weather_url` (יעד: `https://api.tomorrow.io/v4/weather-intelligence/mcp` ב-`streamable-http` ללא אימות), `default_weather_city="Rishon LeZion"`, `default_weather_lat=31.9730`, `default_weather_lng=34.7925`.
  - עדכון `WEATHER_READ_TOOLS` ל-9 כלי Read-Only בלבד: `tio_mcp_apps_show_upcoming`, `tio_mcp_apps_show_summary`, `tio_mcp_apps_show_current_6`, `tio_mcp_apps_show_aqi_mini`, `tio_mcp_apps_show_aqi_6`, `tio_mcp_apps_show_aqi_pollen`, `tio_mcp_apps_show_aqi_pollutant`, `tio_mcp_apps_show_fire`, `tio_mcp_apps_list_widgets`, עם שמירת `MCP_WEATHER_CMD` (`stdio`) ו-`read_weather_forecast_mock` כ-Fallback.
  - עדכון הנחיות `LocalConciergeAndCommuteAgent`, `VacationAndStayPlannerAgent`, `DailyBriefingAgent` ו-`FastOpsAgent` להמרת ערים לקואורדינטות (`units="metric"`), ברירת מחדל ראשון לציון והתראות פעולה בעברית בראש ההודעה (גשם `>= 40%`, עומס חום/קור, `AQI`, אבקנים).
- **תדריך בוקר וכלי Life-Ops (`mcp_server_service/weather_client.py`, `tools_lifeops.py`, `scheduler_service/lifeops_jobs.py`):**
  - לקוח `weather_client.py` (`<=80` LOC, `httpx.AsyncClient`, timeout `5.0s`, ללא PII) לקריאת `tio_mcp_apps_show_summary` מעל JSON-RPC / Streamable HTTP עם חזרה שקטה ל-`None` ב-`429`/`5xx`/Timeout.
  - שימוש ב-`weather_client.py` בתוך `morning_brief_digest`, `commute_weather_check` ו-`daily_morning_brief` רק כש-`use_mock=False` ו-`MCP_WEATHER_URL` מוגדר, עם Fallback ל-`in_memory_fallback`.
- **פקודת טלגרם `/weather` (`notification_service/services/weather_command.py`, `command_router.py`):**
  - מודול `weather_command.py` (`<=60` LOC) המממש `handle_weather_command(chat_id, raw_args)`: ללא ארגומנט -> ראשון לציון (`summary` + `aqi_mini`), עיר בודדת -> תחזית + השוואה לאתמול + `AQI`, 2–6 ערים מופרדות בפסיק -> השוואה מקבילה (`tio_mcp_apps_show_current_6`), בניתוב מהיר (`fast_mode=True`) ל-`ops-agent-service`.

---

# SPEC — שלב 9: Finance Intelligence & Autonomous Self-Improving Platform (`devworkspace-ops-crew`)

כלל מודולי ה-Python החדשים עומדים בתקרת **<=200 שורות קוד** (`AGENTS.md`) עם `In-Memory Fallback` מלא וללא שינויים בתיקיית `app/` המורשת.

## 1. חוזים ואירועים (`shared/`)
- **`shared/schemas_phase9.py`:** מודלי Pydantic v2: `MarketQuote`, `CashflowVarianceReport`, `HitlFeedbackDistillation`, `VoiceBriefingPayload`, `OpsRestartRequest`.
- **`shared/events.py`:** הוספת 4 נושאי Kafka חדשים ל-`ALL_TOPICS` (**26 נושאים סה"כ**): `market.threshold.breached`, `finance.cashflow.anomaly`, `hitl.feedback.distilled`, `ops.voice.briefing.ready`.

## 2. מחברי Finance MCP (26 סה"כ), 2 סוכנים חדשים (29 סה"כ) ו-MCP Gateway (24 כלים)
- **`services/ops_agent_service/mcp_connectors_finance.py`:** חיבור Read-Only Allowlisted ל-`Tiingo MCP` (`TIINGO_READ_TOOLS`) ול-`Coupler.io MCP` (`COUPLER_READ_TOOLS`) עם Redis Cache (`300s` TTL) ו-In-Memory Fallback.
- **`services/ops_agent_service/agents_finance_markets.py` + `agents.py`:** הוספת `MarketAndPortfolioWatcherAgent` ו-`ExpenseAndCashflowAnalystAgent` (**29 סוכנים סה"כ**).
- **`services/mcp_server_service/{tools_finance.py,tools_registry.py}`:** 3 כלי MCP Gateway חדשים (`get_market_snapshot`, `get_fx_rate_ils`, `analyze_cashflow_variance` — **24 כלי MCP סה"כ**).

## 3. Self-Improving HITL Loop, Event-Driven Kafka Swarms, Voice Briefing & Mobile Ops
- **`services/audit_service/hitl_feedback.py` + `ops_agent_service/learned_memory.py`:** האזנה ל-`hitl.action.decided`, סימון `eval_candidate=true` ב-MongoDB 7 על `rejected`/`edited`, הרצת Counterfactual Replay ופרסום `hitl.feedback.distilled` המייצר הצעת `save_learning` (`MEDIUM` HITL) ללא כתיבה אוטומטית לזיכרון.
- **`services/ops_agent_service/event_swarm_router.py`:** מאזין לאירועי Kafka חיים (`webhook.gmail.received`, `webhook.github.received`, `market.threshold.breached`, `finance.cashflow.anomaly`) עם Redis Debounce (`EVENT_SWARM_DEBOUNCE_SECONDS=60`) ועטיפת `<untrusted_data>`.
- **`services/notification_service/services/{voice_briefing.py,ops_commands.py,command_router.py}`:** תדריך בוקר קולי בעברית (`07:30`), Voice HITL Guardrail (חסימת ביצוע ישיר ל-`HIGH`/`CRITICAL` ללא `action_id` + ביטוי אישור), ופקודות `/ops status`, `/ops cost`, `/ops market`, `/ops restart <service>` (`admin` RBAC + Canonical Service Allowlist).
- **`services/hitl_service/{handlers_phase9.py,policies.yaml}` + `scheduler_service/phase9_jobs.py`:** מדיניות `market_alert_rule_update` (`LOW`), `finance_budget_adjustment` (`MEDIUM`) ו-`ops_service_restart` (`CRITICAL`, `allow_auto_approve: false`, `ttl_seconds: 600`), ועבודות Cron `market_watch_30m`, `weekly_cashflow_audit`, `morning_voice_briefing_0730`.

## 4. Observability, Config, Postman Folder 14 & 67 Deterministic Evals
- **Config & Infra:** משתני סביבה `MCP_TIINGO_CMD`, `TIINGO_API_KEY`, `MCP_COUPLER_URL`, `COUPLER_API_TOKEN`, `MARKET_WATCHLIST`, `MARKET_ALERT_THRESHOLD_PCT`, `EVENT_SWARM_DEBOUNCE_SECONDS`, `VOICE_BRIEFING_CRON`, `OPS_CONTROL_MODE` ב-`.env.example`, `docker-compose.yml` ו-`infra/k8s/base/configmap.yaml`.
- **Grafana & Prometheus:** פאנלים 21–24 ב-`infra/grafana/provisioning/dashboards/ops_crew_overview.json` ו-4 כללי התראה ב-`infra/prometheus/alert_rules.yml` (`MarketVolatilityAlertSpike`, `HighEventSwarmDebounceRate`, `LowHITLRejectToLearnRate`, `HighVoiceBriefingLatency`).
- **Postman & Evals:** תיקייה `14 - Finance, Markets & Autonomous Platform (Phase 9)` (`6` בקשות, `72` סה"כ) ו-**67 תרחישי Evals דטרמיניסטיים** (`100%` מעבר ב-`--strict`).

---

# SPEC — שלב 10: Enterprise Hardening, Verified Autonomy & Intelligence Upgrade (`devworkspace-ops-crew`)

כלל קובצי ה-Python תחת `services/`, `shared/` ו-`evals/` עומדים בתקרת **<=200 שורות קוד** הנאכפת ב-CI באמצעות `scripts/check_line_limits.py`, עם `In-Memory Fallback` מלא ואפס שינויים בתיקיית `app/` המורשת.

## 1. חוזים, אירועים (30 נושאים) ומיגרציית Alembic
- **`shared/schemas_phase10.py`:** מודלי Pydantic v2: `MCPToolPin`, `SandboxRunResult`, `PlaybookStep`, `PlaybookDAG`, `ServiceScorecard`, `ConsensusVerdict`.
- **`shared/events.py` + `shared/events_topics.py`:** פיצול ל-<=200 LOC והוספת 4 נושאי Kafka חדשים (**30 נושאים ב-`ALL_TOPICS`**): `mcp.security.alert`, `ci.sandbox.verified`, `playbook.executed`, `redteam.finding.detected`.
- **`services/scheduler_service/alembic/versions/002_phase10_tables.py`:** מיגרציית PostgreSQL ליצירת הטבלאות `kg_edges` (עם אינדקס `(tenant_id, source_entity, valid_to)`), `playbooks` (עם אינדקס `tenant_id`) ו-`mcp_tool_pins` (מפתח מורכב `(server_name, tool_name)`).

## 2. אבטחת MCP, CI Sandbox ו-HITL מורחב (Phase 10.1)
- **`services/mcp_server_service/mcp_firewall.py` + `ops_agent_service/mcp_client.py`:** חתימת `SHA-256` לכל כלי `tools/list`, זיהוי Tool Poisoning/Rug Pull (נשלט ע"י `MCP_FIREWALL_MODE`) וניתוב חריגות ל-`CRITICAL` HITL (`mcp_pin_override`).
- **`services/ops_agent_service/{sandbox_runner.py,ci_healer.py}`:** הרצת Patch + `pytest` + `ruff` בתוך Sandbox מבודד (`E2B` / `Docker` / `Mock`) לפני הצעת PR (`ci_verified_pr_open`, `HIGH` HITL).
- **`services/hitl_service/{rollback_handlers_ext.py,rollback.py,routers/batch_actions.py,policies.yaml}` + `notification_service/services/batch_commands.py`:** מבצעי Undo ל-GitHub/Jira/Todoist/LearnedMemory, נקודת קצה `POST /hitl/actions/batch-approve` ופקודת `/approve_low` בטלגרם לפעולות `LOW` בלבד.

## 3. מודיעין חיפוש, קאש סמנטי, גרף מתמיד וניתוב מודלים (Phase 10.2)
- **`services/search_service/{bilingual_terms.py,query_rewriter.py,reranker.py}`:** הרחבת שאילתות דו-לשונית עברית↔אנגלית ו-Reranker רב-מצבי (`RERANKER_MODE=gemini|cross_encoder|lexical`).
- **`services/ops_agent_service/{semantic_cache_embedder.py,semantic_cache.py}`:** Dense Embeddings (`SEMANTIC_CACHE_EMBEDDER=gemini|local|fallback`) עם Fallback ל-`3-gram` ובידוד `tenant_id` קשיח.
- **`services/ops_agent_service/{kg_store.py,knowledge_graph.py}`:** התמדת קשתות `BiTemporalKnowledgeGraph` ב-PostgreSQL (`InMemory` Fallback) ו-`traverse_blast_radius` ב-Multi-Hop BFS.
- **`services/ops_agent_service/{model_router_cache.py,model_router.py}`:** תמיכת Gemini Context Caching (`GEMINI_CONTEXT_CACHE_ENABLED`), מעקב `EWMA Latency` (`MODEL_EWMA_LATENCY_MS_LIMIT=8000`) ואכיפת תקציב יומי לטננט.

## 4. Playbook Compiler, Service Catalog (27 MCP Tools), Voice Summarizer, Consensus & Fuzzer (Phase 10.3–10.4)
- **`services/ops_agent_service/{playbook_compiler.py,service_catalog.py,routers/ops_catalog.py}` + `scheduler_service/playbook_runner.py` + `api_gateway/security.py`:** חשיפת `POST /api/v1/playbooks/compile` (`HITL MEDIUM`) ו-`GET /api/v1/catalog/scorecards` דרך `api-gateway` עם RBAC ו-`X-Tenant-ID`, והרצת Playbooks דרך `DBOS`.
- **`services/mcp_server_service/{tools_catalog.py,tools_registry.py}`:** רישום `get_service_scorecard`, `get_blast_radius` ו-`compile_playbook` (**27 כלי MCP Gateway סה"כ**).
- **`services/notification_service/{voice_summarizer.py,voice_reply.py,services/voice_briefing.py}`:** סיכום עברי מדובר טבעי (`VOICE_SUMMARY_TARGET_SECONDS=30`, ~90–120 מילים) עם כפתורי המשך אינטראקטיביים בטלגרם.
- **`services/ops_agent_service/adversarial_consensus.py` + `evals/redteam_fuzzer.py`:** קונצנזוס יריב (`Proposer` vs `Critic`, `CONSENSUS_MIN_CONFIDENCE=0.65`) ו-Nightly Red-Team Fuzzer ב-`.github/workflows/evals_nightly.yml`.
- **Observability, Postman & Evals:** פאנלי Grafana **25–28** ב-`ops_crew_overview.json`, תיקייה **15** ב-Postman, ו-**80 תרחישי Evals דטרמיניסטיים** (`100%` מעבר ב-`--strict`).

---

# SPEC — שלב 11: MCP Expansion — DevOps, Social/Product & Travel/Health (`devworkspace-ops-crew`)

כלל המודולים החדשים והמעודכנים תחת `services/ops_agent_service/` עומדים בתקרת **<=200 שורות קוד** (`AGENTS.md`), עם `include_tools` לקריאה בלבד, `is_*_tool_allowed` + `enforce_*_tool_allowlist` (`PermissionError`), עטיפת `<untrusted_data>` ותקצוב `@budget_tool_output()`.

## 1. חבילות מחברי MCP חדשות (14 מחברים — 40 סה"כ)
- **`services/ops_agent_service/mcp_connectors_devops.py` (`DevOpsMCPBundle` — Phase 11A):** `context7`, `playwright`, `sentry`, `docker` (`MCP_CONTEXT7_URL/CMD`, `MCP_PLAYWRIGHT_CMD`, `MCP_SENTRY_URL`, `SENTRY_AUTH_TOKEN`, `MCP_DOCKER_CMD`).
- **`services/ops_agent_service/mcp_connectors_social_product.py` (`SocialProductMCPBundle` — Phase 11B):** `figma`, `linear`, `telegram`, `threads`, `discord`, `reddit` (`MCP_FIGMA_URL`, `MCP_LINEAR_URL`, `MCP_TELEGRAM_CMD`, `TELEGRAM_API_ID/HASH`, `MCP_META_CMD`, `MCP_DISCORD_CMD`, `MCP_REDDIT_CMD`).
- **`services/ops_agent_service/mcp_connectors_travel_health.py` (`TravelHealthMCPBundle` — Phase 11C):** `flights`, `strava`, `garmin`, `rss` (`MCP_FLIGHTS_CMD`, `AMADEUS_API_KEY/SECRET`, `MCP_STRAVA_CMD`, `STRAVA_CLIENT_ID/SECRET`, `MCP_GARMIN_CMD`, `MCP_RSS_CMD`).
- **`services/ops_agent_service/mcp_connectors.py`:** שילוב `devops`, `social_product` ו-`travel_health` בתוך `MCPToolBundle` ו-`__all__` וחיבורם ב-`connect()`.

## 2. חיווט סוכנים (`services/ops_agent_service/agents*.py`)
- **`agents.py`:** הזרקת כלי 11A הפעילים ל-`FastOpsAgent` והעברת `mcp_bundle` אל `build_incident_sre_agent`.
- **`agents_sre.py`:** הזרקת `mcp_bundle.devops.sentry` ו-`mcp_bundle.devops.docker` ל-`IncidentSREAgent`.
- **`agents_creative_sales.py`:** חיווט `figma` ו-`threads` ל-`CreativeAndBrandStudioAgent`.
- **`agents_core.py`:** חיווט `linear` ל-`GitHubDevOpsAgent`.
- **`agents_personal.py`:** חיווט `telegram`, `discord`, `reddit`, `strava`, `garmin` ו-`rss` לסוכנים האישיים (`ExecutiveChiefOfStaffAgent` / `KnowledgeAndStudyCoachAgent`).
- **`agents_business.py`:** חיווט `telegram`, `discord`, `reddit` ל-`CRMAndFollowUpAgent` / `DeepResearchAndMarketAgent`.
- **`agents_lifestyle.py`:** חיווט `flights` לצד `airbnb`, `gmaps` ו-`weather` ב-`VacationAndStayPlannerAgent`.

---

# SPEC — שלב 12: APEV Orchestrator (`Analyze → Plan → Execute → Verify`)

## 1. מודולים חדשים ומעודכנים (`<=200 LOC`)
- **`services/ops_agent_service/apev_orchestrator.py`:** מגדיר את `APEVPlanStep`, `APEVPhaseResult`, `APEVRunResult` ו-`APEVOrchestrator`:
  - **`analyze`:** `AgentGuardrails.check_input`, זיהוי כוונות כתיבה/סיכון, והרכבת הקשר (`ContextManager` + `ConversationMemoryStore`).
  - **`plan`:** פירוק הבקשה לרשימת `APEVPlanStep` (עם סימון `requires_hitl` לפעולות משנות-מצב), כולל שילוב משוב מ-`verify` בסבבי `replan`.
  - **`execute`:** הרצה עמידה דרך `InMemoryDurableRunner.arun_step(workflow_id, step_name, ...)` על גבי `ModelRouter` + `hitl_execution_scope`.
  - **`verify`:** `AgentGuardrails.check_output` + בדיקת תקינות וציון ביטחון (`confidence >= min_confidence`); בכשל ובמגבלת `max_replans` — חזרה אוטומטית לשלב `plan`.
- **`services/ops_agent_service/routers/ops_apev.py`:** חושף `POST /api/v1/ops/apev/run` ו-`POST /api/v1/ops/apev/stream` (`SSE`), מחובר ב-`services/ops_agent_service/main.py` וזמין דרך `api-gateway` תחת `/api/v1/ops/apev/*`.
- **`services/ops_agent_service/config.py` ו-`infra/k8s/base/configmap.yaml`:** משתני `APEV_ENABLED=true`, `APEV_MAX_REPLANS=2`, `APEV_VERIFY_MIN_CONFIDENCE=0.65`.

---

# SPEC — Phase 13 — Existing Agents Architecture Upgrades (`devworkspace-ops-crew`)

כלל המודולים החדשים והמעודכנים כפופים לתקרת **<=200 שורות קוד** (`scripts/check_line_limits.py`), עם `in_memory_fallback` מלא, אפס תלות ברשת חיצונית בבדיקות ו-**0 שינויים בתיקיית `app/` המורשת**.

## 1. Upgrade 1 — Dynamic Tool Filter for `FastOpsAgent`
- **`services/ops_agent_service/tool_router.py` [NEW]:** מגדיר קטגוריות כלים (`workspace`, `github_devops`, `sre_observability`, `finance_markets`, `personal_lifeops`, `creative_social`, `travel_health`) עם ניקוד דו-לשוני (עברית/אנגלית) ופונקציית `select_relevant_tools(prompt, mcp_bundle, base_tools, *, max_tools=8)` הכוללת תמיד כלי ליבה (`search_hybrid_specs`), עד `max_tools=8` כלים מהקטגוריות המובילות, Fallback ל-`workspace`+`github_devops` כש-`score == 0`, וקריאת `_sanitize_gemini_schema` לכל כלי MCP נבחר.
- **`services/ops_agent_service/{config.py,agents.py,routers/ops_run.py}` [UPDATE]:** הוספת `fast_ops_dynamic_tool_filter: bool = True` ו-`fast_ops_max_tools: int = 8` ב-`config.py`; הרחבת `build_fast_ops_agent(..., prompt=None, max_tools=None)` עם תאימות מלאה לאחור כש-`prompt=None`; העברת `prompt` מתוך `routers/ops_run.py`.

## 2. Upgrade 2 — Two-Stage Domain Router for `OpsSupervisor`
- **`services/ops_agent_service/domain_router.py` [NEW]:** מגדיר `AgentDomain = Literal["core", "sre_security", "governance", "personal", "business_sales", "lifestyle", "finance"]`, מממש `classify_domains(prompt, *, max_domains=2)` (דו-לשוני HE/EN, תמיכה בבקשות חוצות-תחומים כמו "בריף בוקר" / "morning brief", Fallback ל-`core`) ו-`build_domain_members(domains, mcp_bundle, make_model)` לבניית ~6–8 סוכנים פעילים ומאוחדים במקום 27.
- **`services/ops_agent_service/{agents.py,agents_core.py}` [UPDATE]:** הוספת `prompt: str | None = None` ל-`build_ops_supervisor`; ניתוב דו-שלבי מופעל רק כש-`prompt` סופק ודגלי השלבים (`include_phase7_agents`, `include_phase8_agents`, `include_phase9_agents`) כולם `None`, לשמירת תאימות 100% לאחור.

## 3. Upgrade 3 — Dynamic DAG Planner & Consensus Verifier for `APEVOrchestrator`
- **`services/ops_agent_service/apev_planners.py` [NEW]:**
  - `build_catalog_dag_planner(catalog=None)`: מפרק בקשות ל-DAG של שלבי `APEVPlanStep` (עם השדות האופציונליים `agent_name`, `depends_on`, `requires_hitl`) על בסיס `ServiceCatalog` + `domain_router.classify_domains`, ומוסיף שלב אימות/תיקון ממוקד כשמתקבל `feedback` מסבב `replan`.
  - `build_consensus_verifier(engine=None)`: מאמת פלטים בתחומי `sre`, `finance`, `security` ו-`release` מול `AdversarialConsensusEngine` ומחזיר `APEVVerification` עם סיבות כשל להזנת `replan`.
- **`services/ops_agent_service/{apev_orchestrator.py,routers/ops_apev.py}` [UPDATE]:** הרחבת `APEVPlanStep` בשדות אופציונליים (`agent_name`, `depends_on`) וחיווט ה-Planner וה-Verifier כברירות מחדל אופציונליות ללא שבירת `tests/test_apev_orchestrator.py`.

## 4. Upgrade 4 — Real-Time Kafka SRE Swarm + KG Blast Radius for `IncidentSREAgent`
- **`services/ops_agent_service/sre_dlq_client.py` [NEW]:** שליפת אירועי DLQ חיים מ-`audit_service`/`mcp_server_service` עם Timeout קשיח של `3s` ו-`in_memory_fallback` מלא, ופונקציית `enrich_incident_blast_radius(service_name, tenant_id, kg_store)` המריצה `bfs_blast_radius`/`traverse_blast_radius` מ-`kg_store.py`.
- **`services/ops_agent_service/{agents_sre.py,event_swarm_router.py}` (+ `shared/events_ext.py` במידת הצורך) [UPDATE]:** חיבור `fetch_dlq_summary` והעשרת `IncidentDiagnosis` (ב-`evidence_refs` ובסיכום הפעולה) בנתוני Blast Radius; הוספת ניתוב `ops.dlq` והתראות SRE ב-`SWARM_TOPIC_ROUTES` להפעלת `IncidentSREAgent` עם Debounce של `60s` ושימור `UNTRUSTED_DATA_SYSTEM_RULE`.

## 5. Upgrade 5 — Adversarial Consensus (`security` & `release`) + Lightweight LLM Critic
- **`shared/schemas_phase10.py` [UPDATE]:** הרחבת `ConsensusVerdict.domain` ל-`Literal["sre", "finance", "security", "release"]`.
- **`services/ops_agent_service/consensus_critics.py` [NEW]:** כללי ביקורת דטרמיניסטיים ל-`security` (`reachability_tier`, מזהה `CVE-YYYY-...`, ראיית קובץ/חבילה, חסימת false-green) ול-`release` (סטטוס CI, שיעור מעבר Evals, מדדי Canary, חסימה ב-CVE קריטי פתוח); ו-`build_lightweight_llm_critic(model_id="gemini-3.5-flash-lite")` המופעל רק ב-`HIGH`/`CRITICAL` כש-`ENABLE_LLM_CRITIC=true` עם Fallback דטרמיניסטי שקט.
- **`services/ops_agent_service/{adversarial_consensus.py,agents_security.py,agents_governance.py}` [UPDATE]:** תמיכה ב-4 הדומיינים ב-`AdversarialConsensusEngine`, וחיווט ל-`AppSecTriageAgent` (לפני `request_security_cve_patch_pr`) ול-`ReleaseCaptainAgent` (`evaluate_readiness` / `verify_post_deploy_canary`) כולל העברת ציון ביטחון והסתייגויות ל-HITL.

## 6. חבילת בדיקות שלב 13 (`tests/`)
- `tests/test_tool_router.py` — סינון דו-לשוני HE/EN, אכיפת `max_tools`, Fallback ב-`score == 0`, ותאימות `prompt=None`.
- `tests/test_domain_router.py` — סיווג דומיינים HE/EN, בקשות חוצות-תחומים ("בריף בוקר"), צמצום סוכנים פעילים ותאימות דגלי שלבים.
- `tests/test_apev_dag_consensus.py` — פירוק DAG מבוסס `ServiceCatalog`, `replan` עם משוב, ואימות קונצנזוס בכל 4 הדומיינים.
- `tests/test_sre_swarm_blast_radius.py` — ניתוב `ops.dlq`/התראות SRE, Debounce של `60s`, `UNTRUSTED_DATA_SYSTEM_RULE`, Fallback ב-`sre_dlq_client` והעשרת `bfs_blast_radius`.
- `tests/test_consensus_security_release.py` — דומייני `security`/`release`, חסימת false-green/CVE קריטי, חיווט ל-`AppSecTriageAgent` ו-`ReleaseCaptainAgent` ו-Fallback אופליין ל-LLM Critic.

---

# SPEC — Phase 14 — Specialist Agents Expansion & K8s Sync (`devworkspace-ops-crew`)

כלל קובצי ה-Python החדשים והמעודכנים עומדים בתקרת **<=200 LOC** (`agents_phase14.py <= 120 LOC`), עם `in_memory_fallback` מלא, אכיפת `HITL` לכל פעולת כתיבה, ו-**0 עריכות ישירות ב-`agents.py`, `ops_run.py`, `ops_apev.py`, `apev_orchestrator.py` וב-`app/`**.

## 1. ארבעת הסוכנים המומחים החדשים (`services/ops_agent_service/`)
- **`agents_qa.py` (`QAPlaywrightAndE2EAgent`, `<=200 LOC`):**
  - `run_e2e_smoke_audit(target_url, service_name, *, sentry_query="")`: בדיקת smoke/E2E משולבת מול Playwright/Sentry/Context7 MCP (`mcp_bundle.devops`), החזרת `status` (`"pass"`/`"fail"`), `findings` ו-`release_blocker: bool`, והפקדת `qa_e2e_bug_issue` / `qa_release_hold` ל-`hitl-service` כש-`release_blocker=True` (עם Fallback מקומי).
  - `build_qa_e2e_agent(model, mcp_bundle) -> Agent`.
- **`agents_dba.py` (`DatabaseAndMigrationGuardianAgent`, `<=200 LOC`):**
  - `audit_migration_safety(sql_or_py_text)`: סורק סטטי למיגרציות Alembic/SQL (`DROP TABLE`, `DROP COLUMN`, `ALTER COLUMN ... TYPE`, `CREATE INDEX` ללא `CONCURRENTLY`, `NOT NULL` ללא `DEFAULT`), מחזיר `risk_level`, `findings`, `recommendations`, ומפקיד `dba_migration_review_issue` ב-`hitl-service` ב-`high`/`critical`.
  - `analyze_query_plan_readonly(sql, *, limit=50)`: אוכף Read-Only קשיח (`SELECT`/`EXPLAIN` בלבד; חוסם DML/DDL ו-multi-statement `;`), כופה `LIMIT <= limit` וכולל `in_memory_fallback`.
  - `build_dba_guardian_agent(model, mcp_bundle) -> Agent` (מחבר כלי `mcp_bundle.postgres` לקריאה בלבד + הכלים המקומיים).
- **`agents_fitness.py` (`FitnessAndWellnessCoachAgent`, `<=200 LOC`):**
  - `build_daily_readiness_brief(*, city="Rishon LeZion", calendar_busy_hours=0.0)`: משלב Strava, Garmin, תחזית Tomorrow.io ועומס יומן להפקת `readiness_score` (`0..100`), `recommended_load`, `recommended_window` ו-`hebrew_summary` לתדריך הבוקר.
  - `build_fitness_wellness_agent(model, mcp_bundle) -> Agent`.
- **`agents_eval_quality.py` (`EvalAndPromptQualityAgent`, `<=200 LOC`):**
  - `analyze_hitl_feedback_loop(actions=None, *, lookback_hours=24)`: שולף פעולות `rejected`/`edited` מ-`hitl-service` (Timeout `3s` + `in_memory_fallback`), מקבץ שגיאות חוזרות לפי `agent_name`/`action_type`, ומגיש `eval_prompt_improvement_proposal` דרך `HITL` בלבד (לעולם אינו עורך פרומפטים או קוד אוטומטית).
  - `build_eval_quality_agent(model) -> Agent`.

## 2. חיווט, קונפיגורציה ותלויות
- **`services/ops_agent_service/agents_phase14.py` [NEW, `<=120 LOC`]:** מרכז את `build_phase14_agents(make_model, mcp_bundle)` בהתאם ל-`settings.phase14_agents_enabled` ומספק עזרי מילות מפתח ל-`domain_router.py`.
- **`services/ops_agent_service/domain_router.py` [UPDATE, `<=200 LOC`]:** חיווט הסוכנים לדומיינים המתאימים (`governance`/`sre_security` ל-QA/DBA/EvalQuality, `lifestyle`/`personal` + תדריך בוקר ל-Fitness) עם מילות מפתח דו-לשוניות HE/EN.
- **`services/ops_agent_service/config.py` [UPDATE] & `requirements.txt`:** הוספת `phase14_agents_enabled: bool = True`, `qa_e2e_timeout_seconds: int = 15`, `dba_explain_limit: int = 50`, `eval_quality_lookback_hours: int = 24`, והצמדת `tokenizers<1.0` ב-`requirements.txt`.

## 3. סנכרון Kubernetes (`infra/k8s/`)
- **`infra/k8s/base/configmap.yaml` [UPDATE]:** הוספת בלוק Phase 13 (`FAST_OPS_DYNAMIC_TOOL_FILTER`, `FAST_OPS_MAX_TOOLS`, `ENABLE_LLM_CRITIC`) ובלוק Phase 14 (`PHASE14_AGENTS_ENABLED`, `QA_E2E_TIMEOUT_SECONDS`, `DBA_EXPLAIN_LIMIT`, `EVAL_QUALITY_LOOKBACK_HOURS`).
- **אימות Kustomize:** ביקורת `infra/k8s/base/services/ops-agent-service.yaml` ואימות `kubectl kustomize infra/k8s/overlays/local` ו-`infra/k8s/overlays/prod`.

## 4. חבילת בדיקות שלב 14 (`tests/`, כל קובץ `<=200 LOC`)
- `tests/test_agents_qa.py`, `tests/test_agents_dba.py`, `tests/test_agents_fitness.py`, `tests/test_agents_eval_quality.py`, ועדכון `tests/test_domain_router.py` לניתוב מילות המפתח של שלב 14.

---

# SPEC — Phase 15 — Self-Hosted Voice Task Agent (`devworkspace-ops-crew`)

מימוש ארכיטקטורת קול בזמן אמת (LiveKit WebRTC + Gemini Live API + Telegram `/call` + Mobile PWA + MCP SQLite Persistence) בתקרת `<=200 LOC` לכל מודול Python.

## 1. מיקרוסרוויס `services/voice_agent/`
- `config.py` (`VoiceAgentSettings`): קונפיגורציית `LIVEKIT_*` (מתג local/Cloud דרך env בלבד), `GEMINI_API_KEY`, `MCP_GATEWAY_URL`, `VOICE_ACCESS_SECRET`, `VOICE_PWA_PUBLIC_URL`, `TELEGRAM_ALLOWED_USER_IDS`, `VOICE_HEALTH_PORT=8081`, `VOICE_GEMINI_MODEL`.
- `schemas.py` & `prompts.py`: סכמות Pydantic v2 (`VoiceTaskDraft`, `VoiceLaunchTokenPayload`, `VoiceTokenResponse`, `TaskCreatedEvent`) ופרומפט עברי-ישראלי המחייב סיכום של משפט אחד ואישור קולי מפורש לפני קריאת כלי כתיבה.
- `mcp_bridge.py` (`MCPTaskBridge`): לקוח `httpx.AsyncClient` אל `POST /api/v1/mcp-server/tools/{create_workspace_task,list_recent_tasks}` עם כותרות `X-MCP-Caller: voice-agent`, `X-User-Role: developer`, `X-Tenant-ID: default`, Timeout של `10s` והודעות שגיאה בעברית.
- `tools.py` & `worker.py`: `create_workspace_task` החוסם `confirmed=False` ללא פנייה ל-Bridge, `list_recent_tasks`, עטיפת `build_livekit_tools`, LiveKit Worker עם Gemini Live `RealtimeModel`, VAD/Barge-in, פרסום ל-data channel `voice_tasks` ו-`aiohttp` `GET /health` בפורט `8081`.

## 2. Gateway Voice Auth & MCP Persistent Voice Tasks
- **`services/api_gateway/voice_token.py` [NEW]:** `POST /api/v1/voice/token` מאמת `X-Voice-Access-Key` (`hmac.compare_digest`) או `launch_token` חד-פעמי HS256 (`purpose == "voice_launch"`, `sub` ב-Allowlist, מניעת Replay דרך `_UsedJtiStore`), מנפיק LiveKit Room JWT ל-15 דקות (`ops-voice-<12hex>`, `livekit.api.AccessToken` עם Fallback ל-`PyJWT`) ומחזיר `{token, room_name, livekit_url}`.
- **`services/mcp_server_service/tools_voice_tasks.py` [NEW] & `tools_registry.py` [UPDATE]:** `create_workspace_task` (`DEV_ADMIN_ROLES`) ו-`list_recent_tasks` (`READ_ONLY_ROLES`) מעל SQLite (`VOICE_TASKS_DB_PATH`, ברירת מחדל `data/voice_tasks.db`), ניתוב אופציונלי `VOICE_ROUTE_TO_APEV=true` ל-`/api/v1/ops/apev/run` ופרסום `ops.run.completed` ל-Kafka (`TOOL_REGISTRY`: `27 -> 29` כלים).

## 3. Telegram `/call` & Notification Dispatch (`services/notification_service/`)
- **`services/voice_call_handler.py` [NEW], `command_router.py` & `telegram_client.py` [UPDATE]:** אימות קשיח `is_voice_user_authorized`, הנפקת `launch_token` ל-120 שניות, ושליחת כפתורי `🎙️ פתח שיחה בטלגרם` (`web_app`) ו-`🌐 פתח בדפדפן (לרכב/בלוטות')` (`url`), לצד פקודת `/call` וכפתור `"🎙️ שיחה קולית"`.
- **`services/dispatcher.py` [UPDATE]:** טיפול מפורש באירוע `ops.run.completed` עם `source == "voice_webrtc"` (שדות `task_id`, `title`, `priority`, `project` עם ברירות מחדל בטוחות) ושליחה לערוץ `telegram`.

## 4. Mobile PWA, LiveKit, Compose & Kubernetes
- **`web/voice-pwa/`:** `index.html` (RTL עברית), `styles.css` (Liquid Glass), `app.js` (מחיקת `launch_token` עם `history.replaceState`, חיבור LiveKit WebRTC, Waveform ב-`<canvas>`, Wake Lock ו-data channel), `manifest.json`, `icon.svg`, `nginx.conf` (`/api/v1/voice/` ו-`/livekit/` WebSocket proxy) ו-`Dockerfile`.
- **תשתית:** `infra/livekit/livekit.yaml`, שירותי `livekit-server`, `voice-agent`, `voice-pwa` ו-Volume מתמיד `voice_tasks_data:/app/data` ב-`docker-compose.yml` ו-`.env.example`, ומניפסטים חדשים/מעודכנים תחת `infra/k8s/base/{infra/livekit.yaml,services/voice-agent.yaml,services/voice-pwa.yaml,services/mcp-server-service.yaml,configmap.yaml,secret.example.yaml,ingress.yaml,kustomization.yaml}` ו-`overlays/local`.

## 5. חבילת בדיקות שלב 15 (`tests/voice_agent/`)
- `tests/voice_agent/test_voice_token.py`, `tests/voice_agent/test_voice_tools.py`, `tests/voice_agent/test_telegram_call.py` ועדכון ספירת הכלים (`29`) ב-`tests/test_mcp_server.py` ו-`tests/test_mcp_new_tools.py`.

---

# SPEC — Phase 16 — Enterprise Standards, AG-UI Control Plane & Autonomous Intelligence (`devworkspace-ops-crew`)

מימוש 6 מסלולי תקנים ארגוניים ותצפיתיות מעל המיקרוסרוויסים הקיימים בתקרת `<=200 LOC` לכל מודול Python, עם `in_memory_fallback` מלא וללא שינויים ב-`app/`.

## 1. Track 1 — MCP `2026-07-28` Specification (`services/mcp_server_service/`)
- **`protocol_2026.py` [NEW, `<=200 LOC`]:**
  - תמיכה ב-Stateless Core (`MCP-Protocol-Version: 2026-07-28`) ללא חובת לחיצת יד של Session.
  - מימוש `server/discover` המחזיר יכולות שרת, גרסת פרוטוקול והרחבות (`io.modelcontextprotocol/tasks`, `io.modelcontextprotocol/apps`).
  - חילוץ ואימות כותרות `Mcp-Method` ו-`Mcp-Name` (SEP-2243), הוספת רמזי Cache (`ttlMs`, `cacheScope`, SEP-2549) לרשימות `tools/list`, `prompts/list`, `resources/list`, מימוש `MRTR` (`resultType: "input_required"` + `inputRequests`/`inputResponses`, SEP-2322) ובנאי `build_mcp_app_payload(app_type, title, data)`.
- **`tasks_extension.py` [NEW, `<=200 LOC`]:** הרחבת `io.modelcontextprotocol/tasks` (`tasks/create`, `tasks/get`, `tasks/update`, `subscriptions/listen`) עם אחסון In-Memory בטוח לבדיקות ול-K8s Stateless.
- **`server.py` [UPDATE, `<=200 LOC`]:** חיווט `server/discover`, `tasks/*`, כותרות `Mcp-Method`/`Mcp-Name`, `MRTR` ורמזי Cache תוך שימור מלא של 29 הכלים ונקודות ה-JSON-RPC/REST הקיימות.

## 2. Track 2 — Ops Control Plane (`AG-UI` + `A2UI`)
- **`services/api_gateway/ag_ui_router.py` [NEW, `<=200 LOC`] & `main.py` [UPDATE, `<=200 LOC`]:**
  - ייצוא `router = APIRouter(prefix="/api/v1/ag-ui", tags=["ag-ui"])` וחיווטו ב-`api_gateway/main.py` לפני נתיב ה-Proxy הכללי.
  - `POST /api/v1/ag-ui/stream` (`text/event-stream`): משדר `RUN_STARTED`, `STATE_SNAPSHOT`, `TOOL_CALL_START`, `A2UI_SURFACE_UPDATE`, `HITL_INTERRUPT` (בסיכון `HIGH`/`CRITICAL`), `TEXT_MESSAGE_CONTENT` ו-`RUN_FINISHED`.
  - `GET /api/v1/ag-ui/surfaces/demo`: מחזיר משטחי `A2UI` דקלרטיביים מאומתי Pydantic (כרטיס HITL v2, APEV DAG, KG Blast Radius, Audit Replay) עם `sanitize_a2ui_surface` החוסם תגיות `<script>` ו-HTML גולמי.
- **`web/control-plane/` [NEW]:** `index.html`, `styles.css`, `app.js`, `nginx.conf`, `Dockerfile` — ממשק Control Plane כהה (RTL עברית + אנגלית) הצורך את `/api/v1/ag-ui/stream` ו-`/api/v1/ag-ui/surfaces/demo` עם מצב Demo אופליין.

## 3. Track 3 — Agentic Identity & OWASP Agentic Top 10 2026
- **`shared/token_exchange.py` [NEW, `<=200 LOC`]:**
  - `exchange_delegated_token(...)` (`RFC 8693`): אכיפת צמצום הרשאות קשיח (`requested_scopes ⊆ subject_scopes`, `ttl_seconds <= 300`), הטמעת `sub`, `act` (שרשרת שחקנים מקוננת), `aud`/`resource` (`RFC 8707`), `scope`, `iss` (`RFC 9207`), `exp`, `iat`, `jti`.
  - `verify_delegated_token(...)` ו-`verify_spiffe_id(spiffe_id, trust_domain="devworkspace.local")` לאימות `spiffe://<trust_domain>/ns/<ns>/sa/<service>`.
- **`services/auth_service/token_exchange_router.py` [NEW, `<=200 LOC`] & `main.py` [UPDATE, `<=200 LOC`]:**
  - ייצוא `router` וחיווטו ב-`auth_service/main.py`: `POST /oauth/token` (`urn:ietf:params:oauth:grant-type:token-exchange`), `GET /.well-known/oauth-client-metadata` (`CIMD`) ו-`POST /auth/spiffe/verify`.
- **`evals/owasp_agentic_2026.py` [NEW, `<=200 LOC`]:** מריץ ביקורת דטרמיניסטית `run_owasp_agentic_audit()` על `ASI01`–`ASI10` (Guardrails, Token Attenuation, MCP Pinning, `<untrusted_data>`) ומחזיר `OwaspAuditReport` (10/10 בדיקות).

## 4. Track 4 — Procedural Agent Skills (`SKILL.md` + `SkillScanner`) (`services/ops_agent_service/`)
- **`skill_scanner.py` [NEW, `<=200 LOC`]:** סורק סטטי בסגנון `SkillSpector` (`scan_skill_content` → `SkillScanReport(safe, risk_score, severity, findings)`) המאתר Prompt Injection, תווי zero-width/BiDi (`\u200b`, `\u202e`), דליפת סודות (`os.environ`, `.env`, `curl.*token`, `base64`), פקודות RCE (`rm -rf`, `eval(`, `exec(`, `subprocess`) ו-`allowed_tools: ["*"]`.
- **`skill_registry.py` [NEW, `<=200 LOC`]:** מפענח `parse_skill_md` (YAML frontmatter + Markdown), מחלקת `SkillRegistry` (רישום מותנה ב-`safe=True`), `match_skills_for_prompt` בשיטת Progressive Disclosure דו-לשונית (HE/EN), ו-`distill_run_to_skill_proposal` המפיק הצעת `skill_register_proposal` (`MEDIUM` HITL) סרוקה מראש ללא הפעלה אוטומטית.

## 5. Track 5 & Track 6 — OTel GenAI SemConv v0.1.0, Online Trace Eval & Shadow/Canary Rollouts
- **`shared/genai_semconv.py` [NEW, `<=200 LOC`]:** קבועים ובנאי תכונות `build_agent_span_attrs`, `build_tool_span_attrs`, `build_mcp_span_attrs`, `build_a2a_span_attrs` (`gen_ai.*`, `mcp.method.name`, `a2a.task.id`) ועזר `record_genai_span` התואם ל-OTel חי ולאספני טסטים בזיכרון.
- **`services/audit_service/online_trace_eval.py` [NEW, `<=200 LOC`]:** `OnlineTraceEvaluator(sample_rate=0.1, drift_threshold=0.75)` הדוגם ריצות `agent_runs`, מדרג Latency SLA / Guardrails / Tool Groundedness / SemConv (`0.0..1.0`), ומחזיר אירוע `eval.online.drift_detected` בירידת ממוצע החלון מתחת לסף.
- **`services/ops_agent_service/shadow_router.py` [NEW, `<=200 LOC`]:** `ShadowCanaryRouter` למצב `shadow` (הרצת מועמד ב-Read-Only קשיח `side_effects_allowed=False` ותיעוד `ShadowComparisonResult`) ולמצב `canary` (פיצול דטרמיניסטי לפי `tenant_id:session_id` עם `auto_rolled_back=True` בחריגת שגיאות/איכות).

## 6. תשתית Docker Compose ו-Kubernetes (`Phase 16.6`)
- **`docker-compose.yml` & `.env.example`:** הוספת שירות `control-plane` (`web/control-plane/Dockerfile`, פורט `${CONTROL_PLANE_PORT:-8091}:80`, `depends_on: [api-gateway]`, Healthcheck ב-`/control-plane/`) ומשתני סביבה של שלב 16 (`CONTROL_PLANE_PORT=8091`, `MCP_PROTOCOL_VERSION=2026-07-28`, `ONLINE_EVAL_SAMPLE_RATE=0.1`, `SHADOW_MODE_ENABLED=false`, `SPIFFE_TRUST_DOMAIN=devworkspace.local`, `SKILL_SCANNER_STRICT=true`).
- **`infra/k8s/`:** יצירת `base/services/control-plane.yaml` (Deployment + ClusterIP `control-plane:80`), עדכון `base/{kustomization,ingress,configmap}.yaml` (נתיב `/control-plane` -> `control-plane:80`, `/api/v1/ag-ui` -> `api-gateway:8000`), ועדכון `overlays/local/kustomization.yaml` ו-`scripts/deploy-local.ps1` לבניית `devworkspace-control_plane:local`.

## 7. חבילת בדיקות שלב 16 (`tests/`, כל קובץ `<=200 LOC`)
- `tests/test_phase16_mcp_2026.py`, `tests/test_phase16_control_plane.py`, `tests/test_phase16_identity_owasp.py`, `tests/test_phase16_skills_scanner.py`, `tests/test_phase16_otel_shadow.py`.

# SPEC — Phase 17 — Autonomous Resilience, Multimodal Ops & Verifiable Governance (`devworkspace-ops-crew`)

מימוש 7 מסלולי אוטונומיה, מולטימודאליות, חוסן וממשל קריפטוגרפי מעל המיקרוסרוויסים הקיימים בתקרת `<=200 LOC` לכל מודול Python, עם `in_memory_fallback` מלא וללא שינויים ב-`app/`.

## 0. סכמות ואירועי Kafka חדשים (`shared/`)
- **`shared/schemas_phase17.py` [NEW, `<=200 LOC`]:**
  - `ElicitationRequestState(request_id, tenant_id, mode: Literal["form","url"], schema_json, url, expires_at, signature)`
  - `TimeTravelForkRequest(trace_id, step_index, state_patch: dict, model_override: str | None, dry_run: bool = True)` ו-`TimeTravelDiffResult`
  - `VisionFrameEnvelope(room_id, tenant_id, mime_type, width, height, timestamp_ms, redacted: bool)`
  - `PromptOptimizationProposal(proposal_id, agent_name, baseline_score, candidate_score, latency_delta_ms, diff_summary, status)`
  - `TenantBudgetDecision(tenant_id, run_id, usage_pct, action: Literal["allow","downgrade","halt"], active_model, remaining_tokens)`
  - `ChaosFaultConfig(fault_type, target_service, latency_ms, error_rate, ttl_seconds)` ו-`GameDayScorecard`
  - `SignedAuditReceipt(receipt_id, action_id, prev_hash, payload_hash, chain_hash, jws_signature, signed_at)` ו-`RemoteA2AAgentCard`
- **`shared/events_topics.py` [UPDATE, `<=200 LOC`]:** הוספת 4 נושאי Kafka חדשים: `eval.regression.detected`, `budget.threshold.breached`, `chaos.gameday.completed`, `audit.receipt.signed`.

## 1. Track 1 — MCP URL-Mode Elicitation & Gateway Enforcement
- **`services/mcp_server_service/elicitation_store.py` [NEW, `<=200 LOC`]:**
  - מנהל `requestState` מבוזר על Redis (`mcp:elicit:{request_id}`, TTL ברירת מחדל `300s`) עם חתימת `HMAC-SHA256` למניעת זיוף בין רפליקות K8s ו-`InMemoryElicitationStore` לבדיקות אופליין.
  - פונקציית `create_url_elicitation(tenant_id, target_url, purpose)` האוכפת חסימת שדות סודיים (`password`, `api_key`, `token`, `secret`) ב-`form` mode ומחייבת `url` mode.
  - פונקציית `consume_elicitation_response(request_id, tenant_id, action: Literal["accept","decline","cancel"], content)` idempotent.
- **`services/api_gateway/mcp_routing_middleware.py` [NEW, `<=200 LOC`] & `main.py` [UPDATE, `<=200 LOC`]:**
  - קורא כותרות `Mcp-Method` ו-`Mcp-Name` ב-`/api/v1/mcp/*` ללא פרסור גוף JSON-RPC, אוכף Rate-Limit לכל `(tenant_id, mcp_name)` ב-Redis/Memory, ומכבד `ttlMs`/`cacheScope` (`private` מבודד לפי `tenant_id`) בתגובות `tools/list` ו-`resources/read`.

## 2. Track 2 — AG-UI Time-Travel Debugger & Fork-and-Replay
- **`services/audit_service/time_travel.py` [NEW, `<=200 LOC`] & `main.py` [UPDATE, `<=200 LOC`]:**
  - `GET /audit/traces/{trace_id}/checkpoints`: מחלץ רשימת Checkpoints סדורה לפי `step_index` מתוך `agent_runs` ב-MongoDB (או `InMemoryAuditStore`).
  - `POST /audit/traces/{trace_id}/fork`: משחזר State עד `step_index`, מחיל `state_patch` + `model_override`, מריץ ענף מפוצל במצב `dry_run=True` כברירת מחדל (ללא Side Effects ללא HITL), ומחזיר `TimeTravelDiffResult` (הבדלי כלים, פלט, טוקנים וציון).
- **`services/api_gateway/ag_ui_timetravel.py` [NEW, `<=200 LOC`]:**
  - `POST /api/v1/ag-ui/fork` (`text/event-stream`): משדר `RUN_STARTED`, `STATE_DELTA` (JSON Patch), `A2UI_SURFACE_UPDATE` (כרטיס Diff) ו-`RUN_FINISHED` עם אכיפת RBAC (`developer`/`admin`).
- **`web/control-plane/` [UPDATE]:** הוספת פאנל **Time-Travel Timeline & Fork Diff** ב-`index.html`, `styles.css` ו-`app.js` (RTL עברית).

## 3. Track 3 — Voice PWA Live Vision & Screen-Share Ops
- **`services/voice_agent/vision_bridge.py` [NEW, `<=200 LOC`] & `worker.py` [UPDATE, `<=200 LOC`]:**
  - קולט פריימים מ-LiveKit Video Track, אוכף Rate-Cap של `1 fps` וגודל מרבי `<=512KB` (JPEG base64), מריץ `VisionFrameGuard` לסימון מטא-דאטה בטוח, ומזרים ל-Gemini Live session.
  - כלי `diagnose_shared_screen(summary_he, suspected_service)` המנתב אבחון Read-Only ל-`IncidentSREAgent` / `QAPlaywrightAndE2EAgent` ושומר על חובת `confirmed=True` לפני כל פעולה משנת-מצב.
- **`web/voice-pwa/` [UPDATE]:** כפתור Toggle אופציונלי **"שתף מסך / מצלמה"** (`getDisplayMedia` / `getUserMedia`) עם אינדיקטור שידור אדום ברור וכיבוי מיידי בלחיצה אחת.

## 4. Track 4 — Closed-Loop Prompt & Router Self-Optimizer
- **`services/ops_agent_service/prompt_optimizer.py` [NEW, `<=200 LOC`]:**
  - מאזין ל-`eval.online.drift_detected` / `eval.regression.detected`, מנתח דפוסי כשל אחרונים ומייצר עד `3` מועמדי פרומפט/ניתוב קצרים.
  - מריץ הערכה מקבילה דרך `ShadowCanaryRouter` (`side_effects_allowed=False`) + דגימת `evals/runner.py --strict`, ורק אם `candidate_score >= baseline_score + 0.05` וללא רגרסיה בבדיקות אבטחה — מפיק `PromptOptimizationProposal` ומגיש בקשת `HITL v2` (`action_type="prompt_promote_proposal"`, רמת `MEDIUM`).
- **`services/hitl_service/policies.yaml` [UPDATE]:** הוספת מדיניות `prompt_promote_proposal` (`risk_level: MEDIUM`, `allow_auto_approve: false`, `ttl_seconds: 3600`).

## 5. Track 5 — Per-Tenant Token Hard-Caps & Auto-Downgrade (`FinOps` v2)
- **`services/ops_agent_service/budget_enforcer.py` [NEW, `<=200 LOC`] & `model_router.py` [UPDATE, `<=200 LOC`]:**
  - עוקב אחר צריכת טוקנים ועלות משוערת ב-Redis Sliding Window (`budget:{tenant_id}:daily` ו-`budget:run:{run_id}`, עם In-Memory Fallback).
  - פונקציית `evaluate_budget(tenant_id, run_id, estimated_tokens)` מחזירה `TenantBudgetDecision`:
    - `< 75%`: `action="allow"` (מודל רגיל).
    - `75%..99%`: `action="downgrade"` (שנמוך אוטומטי ל-`gemini-3.5-flash-lite` + פרסום `budget.threshold.breached`).
    - `>= 100%`: `action="halt"` (עצירת ריצה + פתיחת בקשת HITL להרחבת תקציב).
  - מדדי Prometheus חדשים: `ops_tenant_budget_utilization_ratio`, `ops_budget_downgrades_total`, `ops_budget_halts_total`.

## 6. Track 6 — Agentic Chaos & GameDay Engine
- **`services/ops_agent_service/chaos_injector.py` [NEW, `<=200 LOC`]:**
  - מחלקת `ChaosInjector` הנשלטת ע"י `CHAOS_ENABLED=false` (כבויה כברירת מחדל) וחסומה קשיח כאשר `APP_ENV == "prod"` (זורקת `PermissionError`).
  - תומכת ב-4 סוגי תקלות: `mcp_timeout`, `llm_429`, `redis_disconnect`, `dlq_flood` עם TTL אוטומטי (`<=300s`).
- **`evals/chaos_gameday.py` [NEW, `<=200 LOC`]:**
  - מריץ חבילת תרחישי GameDay דטרמיניסטית (`run_chaos_gameday()`), מודד `mttr_ms`, `circuit_breaker_tripped`, `fallback_succeeded` ו-`zero_unhandled_exceptions`, ומחשב `GameDayScorecard` (`0..100`) המתעדכן ב-`service_catalog.py`.

## 7. Track 7 — Cryptographic HITL Ledger & Outbound A2A Client Mesh
- **`services/audit_service/ledger_signer.py` [NEW, `<=200 LOC`] & `main.py` [UPDATE, `<=200 LOC`]:**
  - עבור כל אירוע `hitl.action.decided` או `hitl.action.undone` בסיכון `HIGH`/`CRITICAL`, יוצר `SignedAuditReceipt` שבו `chain_hash = SHA256(prev_hash + ":" + payload_hash)` וחותם ב-`JWS` (`HS256`/`RS256` דרך מפתח סביבה).
  - חושף `GET /audit/verify-chain?tenant_id=...` המאמת את רציפות השרשרת ומזהה כל חריגה/מחיקה (`valid: bool, broken_at_index: int | None`).
- **`services/ops_agent_service/a2a_client_mesh.py` [NEW, `<=200 LOC`]:**
  - `A2AClientMesh`: מאתר סוכנים מרוחקים מתוך `A2A_ALLOWED_PEERS` (Allowlist קשיח) דרך `GET /.well-known/agent-card.json`, מאמת JWS, מנפיק טוקן מואצל מצומצם דרך `shared/token_exchange.py` (`RFC 8693`), שולח משימה ל-`/api/v1/a2a/tasks`, ועוטף כל תוצאה ב-`<untrusted_data>` דרך `guardrails.py`.

## 8. תשתית, תצפיתיות ובדיקות (`Phase 17.8`)
- **`.env.example`, `docker-compose.yml` & `infra/k8s/base/configmap.yaml`:** הוספת משתני Phase 17 (`ELICITATION_TTL_SECONDS=300`, `VOICE_VISION_MAX_FPS=1`, `PROMPT_OPTIMIZER_MIN_GAIN=0.05`, `TENANT_DAILY_TOKEN_CAP=500000`, `RUN_TOKEN_CAP=50000`, `CHAOS_ENABLED=false`, `AUDIT_LEDGER_SIGNING_KEY`, `A2A_ALLOWED_PEERS`).
- **Grafana & Postman:** פאנלים 29–32 ב-`ops_crew_overview.json` (Budget Utilization, Chaos MTTR, Ledger Chain Status, A2A Outbound Latency) ותיקייה `17 - Phase 17 Resilience, Time-Travel & Ledger` ב-Postman.
- **חבילת בדיקות שלב 17 (`tests/`, כל קובץ `<=200 LOC`):**
  - `tests/test_phase17_elicitation_gateway.py`
  - `tests/test_phase17_time_travel.py`
  - `tests/test_phase17_voice_vision.py`
  - `tests/test_phase17_prompt_optimizer.py`
  - `tests/test_phase17_budget_enforcer.py`
  - `tests/test_phase17_chaos_gameday.py`
  - `tests/test_phase17_ledger_a2a_mesh.py`

# SPEC — Phase 18 — Local PC Ops Bridge (Layer 1: Safe Files, Apps & Governed PowerShell) (`devworkspace-ops-crew`)

מימוש גשר מקומי מאובטח למחשב Windows (שכבה 1) בתקרת `<=200 LOC` לכל מודול Python, עם `InMemoryPCBridgeClient` מלא לבדיקות אופליין וללא שינויים ב-`app/`.

## 0. סכמות ואירועי Kafka חדשים (`shared/`)
- **`shared/schemas_phase18.py` [NEW, `<=200 LOC`]:**
  - `PCBridgeHealth(status, hostname, os_version, killed: bool, allowed_roots: list[str], allowed_apps: list[str])`
  - `PCFileListRequest(root_path, pattern="*", max_entries=100)`, `PCFileReadRequest(file_path, max_bytes=65536)`, `PCFileMoveRequest(source_path, dest_path, dry_run=True)`
  - `PCAppLaunchRequest(app_name, args: list[str] = [], dry_run=True)`
  - `PCPowerShellRequest(command_alias, args: list[str] = [], timeout_seconds=30, dry_run=True)`
  - `PCSystemStats(cpu_percent, ram_percent, disk_free_gb, top_processes: list[dict])`
  - `PCExecutionResult(request_id, action_type, status, stdout, stderr, dry_run_preview, executed_at)`
- **`shared/events_topics.py` [UPDATE, `<=200 LOC`]:** הוספת 3 נושאי Kafka חדשים: `pc.action.requested`, `pc.action.executed`, `pc.bridge.killed`.

## 1. Track 1 — Native Windows Local PC Bridge (`services/local_pc_bridge/`)
- **`config.py` [NEW, `<=200 LOC`]:**
  - `PC_BRIDGE_HOST="127.0.0.1"` (אימות קשיח שמונע Bind ל-`0.0.0.0`), `PC_BRIDGE_PORT=8787`, `PC_BRIDGE_SECRET`, `PC_ALLOWED_ROOTS` (ברירת מחדל: `Desktop`, `Downloads`, תיקיות פרויקטים מאושרות), `PC_ALLOWED_APPS` (`vscode`, `chrome`, `antigravity`, `spotify`, `terminal`, `notepad`), `PC_ALLOWED_PS_ALIASES` (`git_status`, `docker_ps`, `disk_usage`, `clean_temp`, `sys_info`, `top_procs`).
- **`security_guard.py` [NEW, `<=200 LOC`]:**
  - `validate_path_in_allowlist(path, allowed_roots)`: פותר `Path.resolve()`, חוסם Path Traversal (`..`), וחוסם Hard Deny-List (`C:\Windows`, `System32`, `.ssh`, `.env`, `secrets`, `AppData\Local\Google\Chrome\User Data`).
  - `validate_powershell_alias(alias, args)`: מתיר אך ורק `alias` מתוך `PC_ALLOWED_PS_ALIASES`, וחוסם תווי Shell (`;`, `|`, `&`, `` ` ``, `$()`, `>`, `<`, `EncodedCommand`, `iex`).
  - `verify_bridge_hmac(secret, timestamp_str, body_bytes, signature)`: אימות `HMAC-SHA256` בזמן קבוע עם חלון אנטי-Replay `<=60s`.
  - `KillSwitchState`: דגל עצירה מיידית; במצב `killed=True` כל נקודות הקצה (למעט `GET /health`) מחזירות `503 Service Unavailable`.
- **`executors.py` [NEW, `<=200 LOC`]:**
  - `list_files`, `read_text_file` (`<=64KB` + מיסוך PII/סודות), `move_file` (תומך `dry_run=True` להחזרת `dry_run_preview`), `launch_app` (מיפוי קשיח לנתיב/פקודה של אפליקציה מאושרת בלבד), `run_ps_alias` (פקודה פרה-מוגדרת ב-`subprocess.run(..., shell=False, timeout<=30)`), `get_system_stats` (`psutil` אופציונלי עם Fallback בטוח).
- **`main.py` [NEW, `<=200 LOC`]:**
  - FastAPI app עם Middleware לאימות HMAC ו-Kill Switch.
  - Endpoints: `GET /health`, `GET /pc/stats`, `POST /pc/files/list`, `POST /pc/files/read`, `POST /pc/files/move`, `POST /pc/apps/launch`, `POST /pc/powershell/run`, `POST /pc/kill`.
- **`scripts/start_pc_bridge.ps1` [NEW]:** סקריפט הפעלה נוח ל-Windows (טוען `.env` ומריץ `uvicorn services.local_pc_bridge.main:app --host 127.0.0.1 --port 8787`).

## 2. Track 2 — MCP Gateway Tools & HITL v2 Governance
- **`services/mcp_server_service/tools_pc_bridge.py` [NEW, `<=200 LOC`]:**
  - לקוח `PCBridgeClient` (חותם HMAC ושולח ל-`PC_BRIDGE_URL`, עם `InMemoryPCBridgeClient` אוטומטי במצב טסט/אופליין).
  - 5 כלי MCP חדשים הרשומים ב-`tools_registry_ext.py` (`29 -> 34` כלים): `pc_system_stats`, `pc_list_files`, `pc_move_or_organize_files`, `pc_launch_app`, `pc_run_powershell_alias`.
- **`services/hitl_service/policies.yaml` [UPDATE] & `handlers_phase18.py` [NEW, `<=200 LOC`]:**
  - מדיניות `pc_file_organize` (`MEDIUM`, `ttl_seconds: 900`), `pc_app_launch` (`MEDIUM`, `ttl_seconds: 600`), `pc_powershell_run` (`CRITICAL`, `allow_auto_approve: false`, `ttl_seconds: 600`, חתום אוטומטית ב-`ledger_signer.py`).

## 3. Track 3 — `LocalPCOpsAgent` & Telegram `/pc` Commands
- **`services/ops_agent_service/agents_pc_ops.py` [NEW, `<=200 LOC`] & `domain_router.py` [UPDATE, `<=200 LOC`]:**
  - סוכן #34 (`LocalPCOpsAgent`) המנתב בקשות מחשב מקומי (HE/EN: מחשב, קבצים, הורדות, תפתח תוכנה, פאוורשל, שטח דיסק, `pc`, `downloads`, `desktop`, `powershell`), ועוטף כל פלט מה-Bridge ב-`<untrusted_data>` דרך `guardrails.py`.
- **`services/notification_service/services/pc_commands.py` [NEW, `<=200 LOC`] & `command_router.py` [UPDATE, `<=200 LOC`]:**
  - פקודות `/pc status`, `/pc apps` ו-`/pc stop` (Kill Switch מיידי המאומת ב-`admin` RBAC, קורא ל-`POST /pc/kill` ומפרסם `pc.bridge.killed`).

## 4. תשתית, תצפיתיות, Evals וטסטים (`Phase 18.4`)
- **`.env.example`, `docker-compose.yml`, `infra/k8s/base/configmap.yaml`, `infra/k8s/base/secret.example.yaml`:** הוספת `PC_BRIDGE_URL=http://host.docker.internal:8787`, `PC_BRIDGE_PORT=8787`, `PC_BRIDGE_ENABLED=false`, `PC_ALLOWED_ROOTS`, `PC_ALLOWED_APPS` ב-Config, ו-`PC_BRIDGE_SECRET` ב-Secret בלבד; הוספת `extra_hosts: ["host.docker.internal:host-gateway"]` ל-`mcp-server-service` ול-`notification-service`.
- **Postman & Evals:** תיקייה `18 - Local PC Ops Bridge (Phase 18)` (`5` בקשות) + 6 תרחישי Evals חדשים ב-`evals/datasets/` (**96/96**).
- **חבילת בדיקות שלב 18 (`tests/`, כל קובץ `<=200 LOC`):**
  - `tests/test_phase18_pc_bridge_security.py`
  - `tests/test_phase18_mcp_hitl_pc.py`
  - `tests/test_phase18_agent_telegram_pc.py`

---

# SPEC — Phases 19–23 — Service Expansion Suite (`devworkspace-ops-crew`)

מפרט טכני מלא לחמשת שלבי ההרחבה (`19`–`23`) בתקרת `<=200 LOC` לכל מודול Python, עם לקוחות `InMemory` אופליין לבדיקות CI, אפס שינויים ב-`app/`, ותאימות מלאה ל-Docker Compose ו-Kubernetes Kustomize (`local`/`prod`).

## Phase 19 — `webhook_ingestion_service` (`:8010`)
- **`shared/schemas_phase19.py` [NEW, `<=200 LOC`]:** `WebhookEnvelope`, `WebhookVerifyResult`, `DLQEventRecord`, `DLQReplayRequest`, `DLQReplayResult`.
- **`shared/events_topics.py` [UPDATE]:** הוספת 3 נושאי Kafka: `webhook.received`, `webhook.rejected`, `webhook.dlq.replayed`.
- **`services/webhook_ingestion_service/` [NEW, כל קובץ `<=200 LOC`]:**
  - `config.py`: הגדרות פורט `8010`, חלון Replay `300s`, סודות חתימה לפי ספק (`github`, `gmail`, `alertmanager`, `whatsapp`).
  - `verifiers.py`: אימות `HMAC-SHA256` בזמן קבוע לכל ספק ודחיית חתימות חסרות/פגות תוקף (`401`).
  - `dedup.py`: מניעת עיבוד כפול ב-`Redis` (עם `InMemoryDedupStore` אופליין) לפי `(provider, delivery_id)` עם TTL.
  - `dlq_replay.py`: שליפה ו-Replay מבוקר של אירועים מ-`ops.dlq` חזרה ל-Kafka עם Audit Trail.
  - `main.py`: FastAPI (`GET /health`, `POST /webhooks/{provider}`, `GET /api/v1/webhooks/dlq`, `POST /api/v1/webhooks/dlq/{event_id}/replay`).
- **Gateway, MCP & HITL:** ניתוב Proxy מ-`api_gateway` ל-`webhook_ingestion_service`, 2 כלי MCP חדשים (`webhook_dlq_list`, `webhook_dlq_replay` ב-`tools_webhooks.py`, `34 -> 36`), מדיניות `webhook_dlq_replay` (`HIGH`) ב-`policies.yaml`.
- **בדיקות ו-Evals:** `tests/test_phase19_webhook_ingestion.py` + Postman Folder `19` + 4 Evals (`96 -> 100`).

## Phase 20 — `document_ingestion_service` (`:8011`)
- **`shared/schemas_phase20.py` [NEW, `<=200 LOC`]:** `DocumentUploadRequest`, `OCRPageResult`, `StructuredReceipt`, `StructuredContract`, `DocumentIngestionRecord`, `DocumentQueryRequest`.
- **`shared/events_topics.py` [UPDATE]:** הוספת 3 נושאי Kafka: `doc.uploaded`, `doc.ingested`, `doc.failed`.
- **`services/document_ingestion_service/` [NEW, כל קובץ `<=200 LOC`]:**
  - `config.py`: פורט `8011`, מגבלת קובץ (`15MB`), פורמטים מותרים (`pdf`, `png`, `jpg`, `webp`), שפות OCR (`heb+eng`).
  - `ocr_engine.py`: מתאם OCR/Vision מודולרי עם `DeterministicMockOCREngine` לאופליין ומיסוך PII לפני שמירה/LLM.
  - `parsers.py`: חילוץ מובנה לקבלות/חשבוניות (ספק, תאריך, סכום, מטבע, מע"מ, שורות פריטים) ולחוזים/טבלאות.
  - `store.py`: שמירת רשומות מובנות ב-`PostgreSQL` (מיגרציית `Alembic 003`: טבלת `ingested_documents`) + פרסום `doc.ingested` לאינדוקס אוטומטי ב-`rag_service`.
  - `main.py`: FastAPI (`GET /health`, `POST /api/v1/documents/ingest`, `GET /api/v1/documents/{doc_id}`, `POST /api/v1/documents/query`).
- **MCP, Agent & Telegram:** `tools_documents.py` (`doc_ingest_file`, `doc_query_structured`, `doc_get_receipt_summary`, `36 -> 39`), סוכן #35 (`DocumentIngestionAgent` ב-`agents_documents.py` + `domain_router.py`), ותמיכה בקליטת קבצים/תמונות מטלגרם.
- **בדיקות ו-Evals:** `tests/test_phase20_document_ingestion.py` + Postman Folder `20` + 4 Evals (`100 -> 104`).

## Phase 21 — `memory_consolidation_service` (`:8012`)
- **`shared/schemas_phase21.py` [NEW, `<=200 LOC`]:** `MemoryFact`, `MemoryConsolidationBatch`, `MemoryConflictResolution`, `MemoryQueryRequest`, `MemoryForgetRequest`.
- **`shared/events_topics.py` [UPDATE]:** הוספת 3 נושאי Kafka: `memory.consolidated`, `memory.conflict.resolved`, `memory.purged`.
- **`services/memory_consolidation_service/` [NEW, כל קובץ `<=200 LOC`]:**
  - `config.py`: פורט `8012`, פרמטרי דעיכה (`MEMORY_DECAY_HALF_LIFE_DAYS`), סף ביטחון (`>=0.65`), בידוד `tenant_id`.
  - `extractor.py`: זיקוק עובדות אפיזודיות וסמנטיות מאירועי `agent_runs` ותוצאות HITL עם חסימת PII רגיש.
  - `conflict_resolver.py`: זיהוי סתירות מול עובדות קיימות (העדפת מידע חדש/מאומת, סימון `superseded_by`) וחישוב `decay_score`.
  - `store.py`: התמדה ב-`PostgreSQL` (`Alembic 003`: טבלת `consolidated_memories`) + סנכרון וקטורי ל-`ChromaDB` (עם `InMemoryMemoryStore` אופליין).
  - `main.py`: FastAPI (`GET /health`, `POST /api/v1/memory/consolidate`, `POST /api/v1/memory/search`, `GET /api/v1/memory/facts`, `DELETE /api/v1/memory/facts/{fact_id}`).
- **MCP, HITL & Telegram:** `tools_memory.py` (`memory_search_consolidated`, `memory_list_facts`, `memory_forget_fact`, `39 -> 42`), מדיניות `memory_forget_fact` (`MEDIUM`) ב-`policies.yaml`, ופקודות `/memory list|search|forget` בטלגרם.
- **בדיקות ו-Evals:** `tests/test_phase21_memory_consolidation.py` + Postman Folder `21` + 4 Evals (`104 -> 108`).

## Phase 22 — `local_pc_bridge` Layer 2 (Governed GUI & Screen Automation, `127.0.0.1:8787`)
- **`shared/schemas_phase22.py` [NEW, `<=200 LOC`]:** `PCWindowInfo`, `PCScreenCaptureRequest`, `PCScreenCaptureResult`, `PCGuiActionRequest`, `PCGuiActionResult`.
- **`shared/events_topics.py` [UPDATE]:** הוספת 3 נושאי Kafka: `pc.gui.requested`, `pc.gui.executed`, `pc.screen.captured`.
- **`services/local_pc_bridge/` [EXTEND, כל קובץ `<=200 LOC`]:**
  - `gui_guard.py` [NEW]: `PC_ALLOWED_GUI_WINDOWS` Allowlist + Hard Deny-List קשיח לחלונות רגישים (בנקים, מנהלי סיסמאות, `1Password`/`Bitwarden`, חלונות Admin/UAC, `regedit`) + מיסוך PII/טוקנים לפני החזרת Metadata/OCR של צילום מסך.
  - `gui_executors.py` [NEW]: `list_windows`, `capture_screen` (רזולוציה מוגבלת + Redaction), `focus_window`, `gui_click`, `gui_type_text` — עם `dry_run=True` כברירת מחדל ו-Mock דטרמיניסטי אופליין ל-CI.
  - `main.py` [UPDATE]: Endpoints חדשים `GET /pc/gui/windows`, `POST /pc/gui/screen`, `POST /pc/gui/action` (כולם מוגני HMAC + Kill Switch `503`).
- **MCP, HITL & Telegram:** הרחבת `tools_pc_bridge_gui.py` (`pc_list_windows`, `pc_capture_screen`, `pc_gui_action`, `42 -> 45`), מדיניות `pc_gui_action` (`CRITICAL`, `allow_auto_approve: false`, חתימה ב-`ledger_signer.py`) ב-`policies.yaml` + `handlers_phase22.py`, ופקודות `/pc windows` ו-`/pc screen` ב-`pc_commands.py`.
- **בדיקות ו-Evals:** `tests/test_phase22_pc_bridge_gui.py` + Postman Folder `22` + 4 Evals (`108 -> 112`).

## Phase 22.5 — Live PC Screenshot & Telegram `sendPhoto`
- **`shared/schemas_phase22.py` [UPDATE, `<=200 LOC`]:** `PCScreenCaptureResult` עודכן עם `image_base64: str | None = None` ו-`mode: str = "dry_run"`.
- **`services/local_pc_bridge/gui_executors.py` [UPDATE, `<=200 LOC`]:** כאשר `PC_GUI_OFFLINE_MOCK=false` ו-`dry_run=False`, בדיקת Hard Deny-List לחלון המבוקש ולחלון הפעיל (`GetForegroundWindow`) לפני `PIL.ImageGrab.grab()` בזיכרון בלבד, הקטנה ל-`<=PC_GUI_MAX_WIDTH x PC_GUI_MAX_HEIGHT` (`1280x720`) וכיווץ JPEG (`<=512KB`) עם `mode="live"`.
- **`services/notification_service/services/{pc_gui_commands,telegram_client}.py` [UPDATE, `<=200 LOC`]:** הוספת `_telegram_send_photo` (Multipart `sendPhoto`), שליחת `dry_run=False` כאשר `PC_GUI_OFFLINE_MOCK=false`, העברת `image_base64` כתמונה עם כיתוב חלון/רזולוציה/PII, ושמירת `403`/`503`.
- **תלויות:** הוספת `pillow>=10.0.0` ל-`requirements.txt` עבור `PIL.ImageGrab` ב-Bridge המקומי.

## Phase 23 — `israel_lifeops_service` (`:8013`) & `IsraelLifeOpsAgent` (#36)
- **`shared/schemas_phase23.py` [NEW, `<=200 LOC`]:** `ILTransitRequest`, `ILTransitDeparture`, `ILPackageTrackRequest`, `ILPackageStatus`, `ILDiningSearchRequest`, `ILGroceryCompareRequest`.
- **`shared/events_topics.py` [UPDATE]:** הוספת 2 נושאי Kafka: `lifeops.il.alert`, `lifeops.il.briefing`.
- **`services/israel_lifeops_service/` [NEW, כל קובץ `<=200 LOC`]:**
  - `config.py`: פורט `8013`, ברירת מחדל עיר/אזור, Timeout קשיח ומתג `IL_LIFEOPS_OFFLINE_FALLBACK`.
  - `transit_gtfs.py`: שליפת זמני אמת/לו"ז לתחבורה ציבורית בישראל (GTFS / רכבת ישראל / קווי אוטובוס) עם Fallback אופליין.
  - `packages_il.py`: מעקב סטטוס משלוחים וחבילות (דואר ישראל וחברות שילוח מקומיות).
  - `dining_ontopo.py`: חיפוש זמינות שולחנות ותפריטים במסעדות בישראל (Read-Only + החזרת קישור הזמנה בלבד).
  - `prices_il.py`: השוואת מחירי סל מוצרים בסופרמרקטים בישראל לפי עיר/רשת.
  - `main.py`: FastAPI (`GET /health`, `POST /api/v1/il/transit`, `POST /api/v1/il/packages`, `POST /api/v1/il/dining`, `POST /api/v1/il/prices`).
- **MCP, Agent, Scheduler & Telegram:** `tools_israel_lifeops.py` (`4` כלי MCP חדשים, `45 -> 49`, ו-`4` מחברי Read-Only -> `44`), סוכן #36 (`IsraelLifeOpsAgent` ב-`agents_israel_lifeops.py` + `<untrusted_data>` + `domain_router.py`), עבודת תדריך בוקר ב-`scheduler_service` (תחבורה + חבילות פעילות), ופקודות `/il transit|pkg|eat` בטלגרם.
- **בדיקות ו-Evals:** `tests/test_phase23_israel_lifeops.py` + Postman Folder `23` + 4 Evals (`112 -> 116`).
