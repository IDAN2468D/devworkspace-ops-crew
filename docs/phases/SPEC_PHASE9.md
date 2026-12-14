# SPEC — מפרט טכני וארכיטקטורה: שלב 9 (Finance Intelligence & Autonomous Platform)

- **פרויקט:** `devworkspace-ops-crew`
- **תאריך:** `2026-12-07`
- **כלל ברזל (`AGENTS.md`):** כל קובץ Python חדש/מפוצל נשמר מתחת לתקרה של **200 שורות קוד**, עם `In-Memory Fallback` מלא להרצת `pytest` ללא תלות בשירותים חיצוניים.

## 1. ארכיטקטורת זרימת נתונים (Phase 9 Flow)

```mermaid
flowchart TB
    EXT["Tiingo MCP & Coupler.io MCP (Read-Only)"] --> OPS["ops-agent-service :8004"]
    KAFKA["Kafka Event Bus (26 Topics)"] --> SWARM["event_swarm_router.py (60s Debounce)"]
    SWARM --> OPS
    OPS --> FIN["MarketAndPortfolioWatcher & ExpenseCashflowAnalyst"]
    OPS --> HITL["hitl-service :8002 (Policy Engine + CRITICAL Restart)"]
    HITL -->|"hitl.action.decided (reject/edit)"| AUDIT["audit-service :8009 (hitl_feedback.py)"]
    AUDIT -->|"hitl.feedback.distilled"| LEARN["learned_memory.py (HITL-Gated)"]
    SCHED["scheduler-service :8006 (phase9_jobs.py)"] -->|"ops.voice.briefing.ready"| NOTIF["notification-service :8007"]
    NOTIF -->|"Voice Briefing + /ops Commands"| TG["Telegram / WhatsApp"]
    TG -->|"Voice HITL Reply"| NOTIF
    OPS --> MCPSRV["mcp-server-service :8008 (24 Tools)"]
```

## 2. פירוק מודולים (Module Decomposition — <=200 LOC Rule)

```text
shared/
├── schemas_phase9.py                # [NEW <=170 LOC] Pydantic v2: MarketQuote, CashflowVariance, HitlFeedbackDistillation, VoiceBriefingPayload, OpsControlCommand
└── events.py                        # [UPDATE] הוספת 4 נושאי Kafka (סה"כ 26 ב-ALL_TOPICS)

services/ops_agent_service/
├── mcp_connectors_finance.py        # [NEW <=180 LOC] מחברי Tiingo MCP + Coupler.io MCP (Read-Only allowlists + Redis Cache 300s + InMemory fallback)
├── agents_finance_markets.py        # [NEW <=185 LOC] MarketAndPortfolioWatcherAgent + ExpenseAndCashflowAnalystAgent
├── event_swarm_router.py            # [NEW <=175 LOC] מאזין Kafka לאירועים חיים + Redis Debounce 60s + ניתוב לסוכנים
├── mcp_connectors.py                # [UPDATE] חיבור FinanceMCPBundle ל-MCPToolBundle
└── agents.py                        # [UPDATE] רישום 2 הסוכנים החדשים (29 סה"כ)

services/mcp_server_service/
├── tools_finance.py                 # [NEW <=170 LOC] get_market_snapshot, get_fx_rate_ils, analyze_cashflow_variance
└── tools_registry.py                # [UPDATE] רישום 3 כלי MCP חדשים (24 סה"כ) + RBAC

services/audit_service/
└── hitl_feedback.py                 # [NEW <=180 LOC] Self-Improving Loop: קליטת Reject/Edit -> eval_candidate -> Counterfactual Replay -> הצעת LearnedInsight

services/hitl_service/
├── handlers_phase9.py               # [NEW <=165 LOC] מבצעי market_alert_rule_update, finance_budget_adjustment, ops_service_restart (K8s/Docker adapter + mock)
└── policies.yaml                    # [UPDATE] 3 מדיניות HITL חדשות (כולל CRITICAL restart)

services/notification_service/services/
├── voice_briefing.py                # [NEW <=180 LOC] הפקת תדריך בוקר קולי בעברית + פענוח אישור HITL מהודעה קולית
├── ops_commands.py                  # [NEW <=175 LOC] פקודות טלגרם /ops status, /ops cost, /ops market, /ops restart <service>
└── command_router.py                # [UPDATE] ניתוב /ops ל-ops_commands.py

services/scheduler_service/
└── phase9_jobs.py                   # [NEW <=165 LOC] Cron: market_watch_30m, weekly_cashflow_audit, morning_voice_briefing_0730
```

## 3. נושאי Kafka חדשים (`shared/events.py`)

| Topic | Producer | Consumer(s) | תיאור |
| :--- | :--- | :--- | :--- |
| `market.threshold.breached` | `scheduler_service` / `ops_agent_service` | `ops_agent_service`, `notification_service`, `audit_service` | חציית סף מחיר/אחוז במניה, קריפטו או `USD/ILS` |
| `finance.cashflow.anomaly` | `ops_agent_service` | `notification_service`, `audit_service` | זיהוי סטיית הוצאות חודשית או מנוי כפול |
| `hitl.feedback.distilled` | `audit_service` | `ops_agent_service`, `notification_service` | הצעת כלל למידה חדש לאחר `Reject` / `Reply-to-Edit` |
| `ops.voice.briefing.ready` | `scheduler_service` | `notification_service`, `audit_service` | חבילת תדריך בוקר מאוחדת להקראה קולית בטלגרם |

## 4. חוזי מידע (`shared/schemas_phase9.py`)

```python
from datetime import datetime
from typing import Literal
from pydantic import BaseModel, Field

class MarketQuote(BaseModel):
    symbol: str
    asset_type: Literal["stock", "fx", "crypto"]
    price: float
    change_pct_24h: float
    currency: str = "USD"
    source: Literal["tiingo_mcp", "in_memory_fallback"] = "in_memory_fallback"
    as_of: datetime

class CashflowVarianceReport(BaseModel):
    period: str
    total_spend_ils: float
    baseline_ils: float
    variance_pct: float
    flagged_subscriptions: list[str] = Field(default_factory=list)
    recommended_action: str

class HitlFeedbackDistillation(BaseModel):
    action_id: str
    agent_name: str
    decision: Literal["rejected", "edited"]
    user_reason: str
    proposed_rule: str
    eval_candidate_id: str
    requires_hitl_approval: bool = True

class VoiceBriefingPayload(BaseModel):
    date_iso: str
    weather_summary_he: str
    calendar_count: int
    open_prs_count: int
    usd_ils_rate: float
    pending_hitl_count: int
    script_he: str

class OpsRestartRequest(BaseModel):
    service_name: str
    reason: str
    requested_by: str
    tenant_id: str
    dry_run_preview: str
```

## 5. מדיניות HITL ואבטחה (`services/hitl_service/policies.yaml`)

```yaml
  market_alert_rule_update:
    risk_level: LOW
    ttl_seconds: 1800
    allow_auto_approve: true
  finance_budget_adjustment:
    risk_level: MEDIUM
    ttl_seconds: 1800
    allow_auto_approve: false
  ops_service_restart:
    risk_level: CRITICAL
    ttl_seconds: 600
    allow_auto_approve: false
```

- **Voice HITL Guardrail:** פענוח הודעה קולית דרך `multimodal.py` מותר לביצוע `Approve`/`Reject` ישיר רק עבור `LOW`/`MEDIUM`; עבור `HIGH`/`CRITICAL` הסוכן מחזיר כפתור אישור מפורש בטלגרם או דורש ציון מפורש של `action_id` + מילת אישור.
- **Read-Only MCP Allowlists:**
  - `TIINGO_READ_TOOLS = ["get_stock_price", "get_fx_rate", "get_crypto_price", "get_financial_news"]`
  - `COUPLER_READ_TOOLS = ["list_datasets", "query_financial_report", "get_expense_summary"]`
- **Service Restart Allowlist:** `ops_service_restart` מאפשר הפעלה מחדש רק לשמות שירותים קנוניים מתוך `docker-compose.yml` / `infra/k8s/base/services/` ונדחה עם `403` לכל תפקיד שאינו `admin`.

## 6. משתני סביבה חדשים (`.env.example` ו-`infra/k8s/base/configmap.yaml`)

- `MCP_TIINGO_CMD` / `TIINGO_API_KEY` (אופציונלי — Fallback שקט ל-Mock)
- `MCP_COUPLER_URL` / `COUPLER_API_TOKEN` (אופציונלי — Fallback שקט ל-Mock)
- `MARKET_WATCHLIST="USDILS,NVDA,MSFT,BTCUSD"`
- `MARKET_ALERT_THRESHOLD_PCT=3.0`
- `EVENT_SWARM_DEBOUNCE_SECONDS=60`
- `VOICE_BRIEFING_CRON="30 7 * * 0-5"` (ראשון–שישי `07:30` שעון ישראל)
- `OPS_CONTROL_MODE="mock"` (`mock` | `docker` | `k8s`)
