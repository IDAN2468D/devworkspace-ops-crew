# SPEC — מפרט טכני וארכיטקטורה: שלב 7 (Autonomous Engineering & Ops Platform)

- **פרויקט:** `devworkspace-ops-crew`
- **תאריך:** `2026-12-03`
- **כלל ברזל (`AGENTS.md`):** כל קובץ Python חדש/מפוצל נשמר מתחת לתקרה של **200 שורות קוד**, עם `In-Memory Fallback` מלא להרצת `pytest` ללא תלות בקונטיינרים חיים.

## 1. ארכיטקטורת מערכת מורחבת (Phase 7 Flow)

```mermaid
flowchart TB
    EXT["External A2A Agents / IDE"] --> GW["api-gateway :8000 (JWT, RBAC, A2A Card, Webhooks)"]
    TG["Telegram / Slack / Alertmanager"] --> GW
    GW --> OPS["ops-agent-service :8004 (Agno 2.5+ Route/Tasks + DBOS Durable)"]
    OPS --> BUDGET["Tool Output Budgeter & Guardrails"]
    OPS --> LEARN["Learned Memory (ChromaDB via HITL)"]
    OPS --> GRAPH["Bi-Temporal Knowledge Graph"]
    OPS --> MCPSRV["mcp-server-service :8008 (Unified MCP Gateway)"]
    OPS --> HITL["hitl-service :8002 (Policy Engine + Rollback)"]
    SCHED["scheduler-service :8006 (24/7 Operator + Cron)"] --> KAFKA["Kafka Event Bus"]
    KAFKA --> OPS
    KAFKA --> AUDIT["audit-service :8009 (MongoDB 7 + FinOps Agg)"]
    MCPSRV --> PROM["Prometheus & Tempo"]
    MCPSRV --> GH["GitHub & OSV Security API"]
```

## 2. פירוק מודולים (Module Decomposition — <=200 LOC Rule)

```text
services/ops_agent_service/
├── agents_sre.py           # [NEW] IncidentSREAgent + כלי קריאת Prometheus/Tempo/DLQ
├── agents_security.py      # [NEW] AppSecTriageAgent + FalsifierAgent (Reachability & Falsification)
├── agents_governance.py    # [NEW] FinOpsTokenGuardianAgent, SpecDriftAndDocsAgent, ReleaseCaptainAgent, MeetingIntelAgent
├── output_budget.py        # [NEW] Tool Output Budgeting Middleware (קיצוץ/סיכום פלטים > 4000 תווים)
├── learned_memory.py       # [NEW] Agno Learned Memory (חיפוש תובנות ב-ChromaDB + save_learning דרך HITL)
├── durable_runner.py       # [NEW] DBOS Transact Workflows & Steps על PostgreSQL הקיים + InMemory fallback
├── knowledge_graph.py      # [NEW] Bi-Temporal Knowledge Graph (Service <-> Repo <-> Owner <-> SPEC <-> Incident)
└── agents.py               # [UPDATE] תמיכה ב-Team mode="route" / "tasks" ורישום הסוכנים החדשים

services/api_gateway/
├── a2a_router.py           # [NEW] GET /.well-known/agent-card.json + A2A v1.0.1 Task State Machine + SSE
└── webhooks.py             # [UPDATE] קליטת Alertmanager Webhook + OSV/Advisory Trigger

services/mcp_server_service/
├── tools_sre.py            # [NEW] query_prometheus_instant, query_tempo_traces, check_service_graph
├── tools_security.py       # [NEW] scan_dependencies_osv, check_ingress_reachability, verify_spec_drift
└── tools_registry.py       # [UPDATE] רישום 6 כלי MCP חדשים + אכיפת RBAC

services/scheduler_service/
└── operator_jobs.py        # [NEW] 5 משימות פרואקטיביות (Operator Sweep, Pre-Meeting, Weekly DLQ, CVE, Post-Deploy)

shared/
├── schemas_phase7.py       # [NEW] מודלי Pydantic v2 לשלב 7 (SRE, AppSec, FinOps, A2A, LearnedMemory, Graph)
└── events.py               # [UPDATE] נושאי Kafka חדשים (sre.incident.diagnosed, security.cve.verified, finops.anomaly.detected, a2a.task.updated)
```

## 3. חוזי מידע (Pydantic v2 Schemas — `shared/schemas_phase7.py`)

```python
from datetime import datetime
from typing import Any, Literal
from pydantic import BaseModel, Field

class IncidentDiagnosis(BaseModel):
    incident_id: str
    service_name: str
    severity: Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]
    root_cause_summary: str
    correlated_trace_ids: list[str] = Field(default_factory=list)
    suspect_commits: list[str] = Field(default_factory=list)
    recommended_action: Literal["rollback", "open_issue", "scale", "observe"]
    confidence: float = Field(ge=0.0, le=1.0)

class SecurityFindingVerdict(BaseModel):
    cve_id: str
    package_name: str
    affected_services: list[str]
    reachability_tier: Literal["internet_unauth", "internet_auth", "internal", "unused_image"]
    falsifier_status: Literal["confirmed", "disproved", "inconclusive"]
    evidence: str
    root_cause_file: str
    recommended_fix_pr: dict[str, Any] | None = None

class FinOpsAnomalyReport(BaseModel):
    tenant_id: str
    window_hours: int = 24
    total_cost_usd: float
    baseline_cost_usd: float
    cache_hit_rate: float
    top_offending_agent: str
    recommended_policy_patch: dict[str, Any] | None = None

class LearnedInsight(BaseModel):
    learning_id: str
    title: str
    domain: Literal["sre", "security", "finops", "workspace", "code_review"]
    actionable_rule: str
    source_run_id: str
    approved_by: str | None = None
    created_at: datetime

class A2ATaskState(BaseModel):
    task_id: str
    tenant_id: str
    status: Literal["submitted", "working", "input-required", "auth-required", "completed", "failed", "canceled", "rejected"]
    hitl_action_id: str | None = None
    artifacts: list[dict[str, Any]] = Field(default_factory=list)
    updated_at: datetime

class BiTemporalEdge(BaseModel):
    source_entity: str
    relation: str
    target_entity: str
    valid_from: datetime
    valid_to: datetime | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
```

## 4. פרוטוקולים, נקודות קצה ו-HITL Policy

### א. נקודות קצה חדשות (דרך `api-gateway :8000`)

| שיטה | נתיב | הרשאות RBAC | תיאור |
| :--- | :--- | :--- | :--- |
| `GET` | `/.well-known/agent-card.json` | ציבורי | חשיפת כרטיס סוכן תקני A2A v1.0.1 (Capabilities, Skills, Auth Schemes, JWS) |
| `POST` | `/api/v1/a2a/tasks` | `developer`, `admin` | יצירת משימת A2A חדשה והרצה אסינכרונית עם SSE Streaming |
| `GET` | `/api/v1/a2a/tasks/{task_id}` | `viewer`, `developer`, `admin` | בדיקת מצב משימת A2A ומיפוי אוטומטי ל-`input-required` כשממתינה ל-HITL |
| `POST` | `/api/v1/webhooks/alertmanager` | HMAC / Secret | קליטת התראות Prometheus Alertmanager והזנקת `IncidentSREAgent` |
| `GET` | `/api/v1/ops/learnings` | `viewer`, `developer`, `admin` | שליפת תובנות `Learned Memory` מאושרות לפי `domain` ו-`tenant_id` |
| `GET` | `/api/v1/ops/graph/neighbors` | `viewer`, `developer`, `admin` | תשאול הגרף הדו-זמני (`entity`, `as_of` timestamp) |

### ב. עדכון `services/hitl_service/policies.yaml`

```yaml
actions:
  save_learning:
    risk_level: MEDIUM
    ttl_seconds: 86400
    allow_auto_approve: false
  sre_deployment_rollback:
    risk_level: HIGH
    ttl_seconds: 900
    allow_auto_approve: false
  security_cve_patch_pr:
    risk_level: HIGH
    ttl_seconds: 3600
    allow_auto_approve: false
  finops_router_policy_update:
    risk_level: MEDIUM
    ttl_seconds: 3600
    allow_auto_approve: false
  docs_drift_pr:
    risk_level: MEDIUM
    ttl_seconds: 7200
    allow_auto_approve: true
  release_publish_tag:
    risk_level: HIGH
    ttl_seconds: 1800
    allow_auto_approve: false
```

### ג. נושאי Kafka חדשים (`shared/events.py`)
- `sre.incident.diagnosed` — מופק על ידי `IncidentSREAgent`, נצרך על ידי `notification_service` ו-`audit_service`.
- `security.cve.verified` — מופק רק לאחר אישור `FalsifierAgent` (`falsifier_status == "confirmed"`).
- `finops.anomaly.detected` — מופק בעת חריגת עלות > `150%` מהבייסליין היומי.
- `spec.drift.detected` — מופק בסריקת PR ממוזג בעת פער מול `SPEC.md` או תקרת 200 השורות.
- `a2a.task.updated` — מעדכן מצב A2A Task בכל שינוי ב-HITL או בסיום ריצה.

## 5. פירוט מנגנוני ליבה (Engineering Details)

- **Durable Execution (`durable_runner.py`):** שימוש ב-`dbos` (`DBOS Transact`) המחובר לאותו `POSTGRES_URL` הקיים (טבלאות מערכת בסכמה נפרדת `dbos`). כל קריאת כלי חיצונית עטופה ב-`@DBOS.step` וכל ריצת משימה מרובת-שלבים ב-`@DBOS.workflow`. בהפעלה בטסטים (`DBOS_ENABLED=false`) פועל `InMemoryDurableRunner` עם יומן צעדים זהה.
- **Tool Output Budgeting (`output_budget.py`):** Decorator גלובלי לכל כלי ה-SRE/GitHub/RAG. אם פלט כלי עובר `4,000` תווים: מבצע סינון JSON/לוגים (שומר שורות `ERROR`/`WARN`, 20 שורות ראשונות ו-20 אחרונות, ומצרף מטא-דאטה של סך השורות שסוננו) כדי למנוע ניפוח Context ו-OOM.
- **Agno Learned Memory (`learned_memory.py`):** אוסף ChromaDB ייעודי (`learned_ops_memory`) מבודד לפי `tenant_id`. לפני כל ריצה, הסוכן מבצע `search_learnings(query, domain, top_k=3)`. לשמירת תובנה חדשה, הסוכן קורא ל-`propose_learning` המפקיד פעולת `save_learning` ב-`hitl-service` — התובנה נשמרת ב-ChromaDB רק לאחר אישור `Approve`.
- **Agno 2.5+ Dynamic Team Mode (`agents.py`):**
  - בקשות חד-דומייניות (כמו "בדוק התראת Prometheus" או "סרוק CVE") מנותבות ב-`mode="route"` ישירות לסוכן המומחה ללא סיכום כפול.
  - משימות מורכבות רב-סוכניות (כמו Release Gate או Post-Incident Investigation) רצות ב-`mode="tasks"` עם רשימת משימות משותפת ו-`fallback_models` מובנה.
- **Observability (Prometheus & Grafana):** מדדים חדשים ב-`ops_crew_overview.json`: `sre_incidents_diagnosed_total`, `appsec_findings_falsified_total`, `finops_cost_anomaly_usd`, `learned_memory_hits_total`, `durable_workflow_recoveries_total`, ו-`a2a_tasks_total{status}`.
