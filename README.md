<div align="center">

# 🚀 DevWorkspace Ops Crew

**פלטפורמת Multi-Agent אוטונומית לניהול DevOps, SRE, אבטחה, פרודוקטיביות ופיננסים**
`10` מיקרוסרוויסים • `29` סוכני Agno • `24` כלי MCP Gateway • `26` נושאי Kafka • שער `HITL v2` • בוט Telegram קולי + אוואטר Simli

[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-10%20Microservices-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Agno](https://img.shields.io/badge/Agno%202.5%2B-29%20Agents-6366F1?style=for-the-badge&logo=openai&logoColor=white)](https://github.com/agno-agi/agno)
[![MCP & A2A](https://img.shields.io/badge/Protocols-MCP%20%2B%20A2A%20v1.0.1-7C3AED?style=for-the-badge)](#-צוות-הסוכנים-וחיבורי-mcp-פעילים)
[![Kafka & K8s](https://img.shields.io/badge/Infra-Kafka%20%2B%20K8s%20%2B%20Docker-2496ED?style=for-the-badge&logo=kubernetes&logoColor=white)](#-הפעלה-מהירה)
[![Pytest](https://img.shields.io/badge/Pytest-288%20Passing-22C55E?style=for-the-badge&logo=pytest&logoColor=white)](#-בדיקות-evals-ו-postman)
[![Evals](https://img.shields.io/badge/Evals-67%2F67%20Passing-8B5CF6?style=for-the-badge)](#-בדיקות-evals-ו-postman)
[![Ruff](https://img.shields.io/badge/Lint-Ruff%20Clean-D7FF64?style=for-the-badge&logo=ruff&logoColor=black)](#-בדיקות-evals-ו-postman)

[יכולות מרכזיות](#-יכולות-מרכזיות) • [ארכיטקטורה](#-ארכיטקטורת-המערכת) • [מיקרוסרוויסים](#-מיקרוסרוויסים-ותשתיות) • [סוכנים ו-MCP](#-צוות-הסוכנים-וחיבורי-mcp-פעילים) • [הפעלה מהירה](#-הפעלה-מהירה) • [בוט טלגרם](#-בוט-telegram-קול-ואוואטר-simli) • [בדיקות ו-Evals](#-בדיקות-evals-ו-postman) • [מבנה הפרויקט](#-מבנה-הפרויקט)

</div>

---

## ✨ יכולות מרכזיות

`DevWorkspace Ops Crew` מאחדת אוטומציה חכמה עבור **Google Workspace** (`Gmail`, `Drive`, `Calendar`), **GitHub**, **Jira**, **SRE & AppSec**, **FinOps**, **Life-Ops** ו-**Finance Intelligence** מעל ארכיטקטורה מונחית-אירועים (`Event-Driven`) מאובטחת ועמידה.

| תחום | עיקרי היכולות |
| :--- | :--- |
| 🤖 **תזמור רב-סוכני (`29` סוכנים)** | `OpsSupervisor` במצבי `route` (ניתוב ישיר החוסך `30%–50%` RPM) ו-`tasks` (משימות מורכבות), לצד `FastOpsAgent` מהיר לטלגרם ו-`Event-Driven Kafka Swarms` עם `60s` Debounce. |
| 🛡️ **אבטחה ושער אישורים (`HITL v2`)** | גישת **Read-Only** בלבד לכל כלי ה-MCP. כל פעולת כתיבה עוברת דרך `hitl-service` (מנוע מדיניות `LOW`–`CRITICAL`, עריכה, `TTL`, `Undo`, `Idempotency`) עם **Self-Improving Loop** מדחיות/עריכות. |
| 🧠 **זיכרון, חיפוש ועמידות** | חיפוש היברידי (`RRF` מעל `ChromaDB` + `Elasticsearch 8.15`), זיכרון תובנות מוגן HITL (`Learned Memory`), גרף ידע דו-זמני (`Bi-Temporal Graph`), `Semantic Cache` ו-`DBOS Transact` (`0%` כפילות צעדים). |
| ⏰ **אוטומציה פרואקטיבית 24/7** | מתזמן `Cron` מתמיד (`PostgreSQL`) ל-`Operator Sweep`, סריקות `CVE`, `Post-Deploy Canary`, תדריך בוקר קולי (`07:30`), ניטור שוק/מט"ח (`USD/ILS`), ביקורת תזרים ו-Webhooks חיים (`GitHub`, `Gmail`, `Alertmanager`, `WhatsApp`). |
| 📱 **מובייל, קול ואוואטר** | בוט `Telegram` חי (`Long Polling` ללא `ngrok`), מענה קולי בעברית (`edge-tts`), אוואטר `Simli WebRTC`, פקודות `/ops` ו-`/weather` (`Tomorrow.io`), והפקת דו"ח `PDF` ל-Drive + מייל סיכום באישור. |
| 📊 **ניטור, ביקורת ושחזור** | `OpenTelemetry` (`Grafana Tempo`), מדדי `Prometheus` + דשבורד `Grafana` (`24` פאנלים), `Kafka DLQ`, ו-`audit-service` (`MongoDB 7`) ל-**Time-Travel Replay** וייצוא `Eval JSONL`. |

---

## 🏗️ ארכיטקטורת המערכת

```mermaid
flowchart TB
    subgraph Clients["Clients & Triggers"]
        USER["Web / Swagger / Postman"]
        BOT["Telegram • WhatsApp • Slack"]
        EXT["MCP & A2A v1.0.1 Clients"]
        HOOKS["GitHub • Gmail • Alertmanager"]
    end

    GW["api-gateway :8000<br/>JWT • RBAC • Rate Limit • A2A • Webhooks"]

    subgraph Services["9 Backend Microservices"]
        AUTH["auth-service :8001<br/>Google OAuth • JWT"]
        HITL["hitl-service :8002<br/>HITL v2 Policy • Write Handlers"]
        RAG["rag-service :8003<br/>ChromaDB SPEC RAG"]
        OPS["ops-agent-service :8004<br/>29 Agents • MCP • DBOS • Swarms"]
        SEARCH["search-service :8015<br/>Hybrid RRF • Elasticsearch"]
        SCHED["scheduler-service :8006<br/>Persistent Cron • Proactive Jobs"]
        NOTIF["notification-service :8007<br/>Telegram Voice/Avatar • Slack • WA"]
        MCPSRV["mcp-server-service :8008<br/>Unified MCP Gateway (24 Tools)"]
        AUDIT["audit-service :8009<br/>MongoDB Audit • Replay • HITL Loop"]
    end

    subgraph Infra["Data, Messaging & Observability"]
        DATA[("PostgreSQL 16 • MongoDB 7<br/>Redis 7 • ChromaDB • ES 8.15")]
        KAFKA{{"Apache Kafka KRaft<br/>26 Topics + ops.dlq"}}
        OBS["Prometheus • Grafana • Tempo"]
    end

    USER & HOOKS --> GW
    EXT --> MCPSRV
    BOT <--> NOTIF

    GW --> AUTH & HITL & RAG & OPS & SEARCH & SCHED & NOTIF & MCPSRV & AUDIT
    AUTH & HITL & RAG & OPS & SEARCH & SCHED & NOTIF & AUDIT <--> KAFKA
    AUTH & HITL & RAG & OPS & SEARCH & SCHED & AUDIT --> DATA
    OBS -.-> GW & OPS & HITL & AUDIT
```

---

## 🧩 מיקרוסרוויסים ותשתיות

### `10` המיקרוסרוויסים

| שירות | פורט | תפקיד עיקרי |
| :--- | :---: | :--- |
| **`api-gateway`** | `8000` | שער אחיד: `JWT`/`RBAC`, `Rate Limiting`, `SSE`, `Webhooks` ושער `A2A v1.0.1` (`/.well-known/agent-card.json`) |
| **`auth-service`** | `8001` | `Google OAuth 2.0`, הנפקת `JWT` (`role` + `tenant_id`) ורענון טוקנים אוטומטי |
| **`hitl-service`** | `8002` | תור אישורים `HITL v2` (מדיניות `LOW`–`CRITICAL`, `Edit`, `Undo`, `TTL`) וביצוע `Write Handlers` |
| **`rag-service`** | `8003` | סנכרון אינקרמנטלי (`SHA-256`) וחיפוש סמנטי במסמכי `SPEC` ב-`ChromaDB` |
| **`ops-agent-service`** | `8004` | `29` סוכני `Agno`, חיבורי `MCP`, `EventSwarmRouter`, `Guardrails`, `Learned Memory`, `DBOS` ו-`Knowledge Graph` |
| **`search-service`** | `8015` | צרכן `Kafka` ל-`Elasticsearch 8.15` וחיפוש היברידי (`RRF` + `Reranker`) |
| **`scheduler-service`** | `8006` | מתזמן `Cron` מתמיד (`PostgreSQL`) למשימות Operator, Life-Ops, Finance ותדריך בוקר קולי |
| **`notification-service`** | `8007` | בוט `Telegram` (קול, אוואטר `Simli`, `/ops`, `/weather`, `PDF` באישור), `WhatsApp` ו-`Slack` |
| **`mcp-server-service`** | `8008` | **Unified MCP Gateway** (`JSON-RPC 2.0` + REST) החושף `24` כלים, Prompts ו-Dynamic Resources |
| **`audit-service`** | `8009` | ביקורת בלתי-משתנה (`MongoDB 7`), **Time-Travel Replay**, דוחות Aggregation ו-**Self-Improving HITL Loop** |

> **תשתיות (`Docker Compose` / `K8s`):** `PostgreSQL 16` (`:5432`, `auth_db`/`hitl_db`/`scheduler_db`/`dbos`) • `MongoDB 7` (`:27017`) • `Apache Kafka KRaft` (`:29092`, `26` Topics + `ops.dlq` + `Kafka UI :8080`) • `Elasticsearch 8.15` (`:9200`) • `Redis 7` (`:6379`) • `Grafana Tempo` (`:3200`) • `Prometheus` (`:9090`) • `Grafana` (`:3000`).

---

## 🤖 צוות הסוכנים וחיבורי MCP פעילים

### הרכב צוות הסוכנים (`29` סוכני `Agno 2.5+`)

- **תזמור (`2`):** `OpsSupervisor` (מצבי `route` / `tasks`) ו-`FastOpsAgent` (מצב מהיר לטלגרם).
- **ליבה (`5`):** `GmailAgent`, `DriveLibrarianAgent`, `GoogleCalendarAgent`, `GitHubDevOpsAgent`, `CodeReviewAgent`.
- **Autonomous Engineering & SRE (`7`):** `IncidentSREAgent`, `AppSecTriageAgent`, `FalsifierAgent`, `FinOpsTokenGuardianAgent`, `SpecDriftAndDocsAgent`, `ReleaseCaptainAgent`, `MeetingIntelAgent`.
- **Personal, Business & Lifestyle Ops (`13`):** סוכני פרודוקטיביות, לידים, קבלות, נסיעות, מזג אוויר, תוכן ועיצוב (`Notion`, `Slack`, `Todoist`, `Airbnb`, `Tomorrow.io`, `YouTube`, `Spotify`).
- **Finance & Markets (`2`):** `MarketAndPortfolioWatcherAgent` (מניות, קריפטו, `USD/ILS`) ו-`ExpenseAndCashflowAnalystAgent` (תזרים ומנויים כפולים).

### חיבורי MCP ו-API פעילים ומאומתים (`Kubernetes` + `Telegram`)

| שירות / שרת | אופן חיבור | שימוש עיקרי (`Read-Only` + `HITL` לכתיבה) |
| :--- | :--- | :--- |
| **Unified MCP Gateway** | `HTTP JSON-RPC 2.0` (`:8008`) | `24` כלי MCP פנימיים (RAG, Search, GitHub, SRE, Life-Ops, Finance) |
| **Google Workspace** | `Google OAuth 2.0` ישיר | קריאת `Gmail`, `Drive`, `Calendar` + טיוטות, `PDF` ואירועים דרך `HITL` |
| **GitHub & Jira Cloud** | `stdio MCP` + REST API | `Issues`, `PRs`, `Commits`, `Jira Projects/Issues` + כתיבה דרך `HITL` |
| **Tiingo Finance MCP** | `stdio` (`tiingo_mcp_server.py`) | מחירי מניות, קריפטו, שער `USD/ILS` חי וחדשות פיננסיות |
| **Tomorrow.io Weather** | `streamable-http` (ללא מפתח API) | `9` כלי `tio_mcp_apps_*` (תחזית, `AQI`, אבקנים, שריפות) + `Redis 15m Cache` |
| **Notion, Slack, Todoist** | `stdio MCP` | חיפוש דפי Notion, ערוצי/שרשורי Slack ומשימות Todoist |
| **Airbnb, Spotify, YouTube** | `stdio MCP` + Transcript API | חיפוש לינה, פלייליסטים ותמלול סרטוני YouTube |
| **PostgreSQL MCP** | `stdio MCP` | שאילתות `SELECT` בלבד (`Read-Only`) עם `LIMIT` ו-Timeout קשיח |

---

## 🚀 הפעלה מהירה

### 1. הרצה מקומית עם `Docker Compose`

```bash
# 1. העתקת משתני סביבה (הזן לפחות GOOGLE_API_KEY; השאר פועלים ב-dry_run אם חסרים)
cp .env.example .env

# 2. בנייה והרמת 10 המיקרוסרוויסים והתשתיות
docker compose up -d --build

# 3. בדיקת תקינות מאוחדת
curl http://127.0.0.1:8000/health
```

| ממשק | כתובת מקומית | תיאור |
| :--- | :--- | :--- |
| **Swagger UI** | `http://127.0.0.1:8000/docs` | תיעוד ובדיקת כל נקודות הקצה ב-`api-gateway` |
| **Aggregated Health** | `http://127.0.0.1:8000/health` | סטטוס מאוחד של כל `10` המיקרוסרוויסים |
| **A2A Agent Card** | `http://127.0.0.1:8000/.well-known/agent-card.json` | כרטיס סוכן `A2A v1.0.1` חתום `JWS` |
| **Avatar Web UI** | `http://127.0.0.1:8000/avatar` | ממשק אוואטר `Simli` מדבר בעברית |
| **Kafka UI / Grafana / Prom** | `:8080` • `:3000` (`admin`/`admin`) • `:9090` | ניטור אירועים, מדדים ו-Traces |

### 2. פריסה על `Kubernetes` (`Kustomize`)

תצורת K8s מלאה נמצאת תחת `infra/k8s/` (`base`, `overlays/local`, `overlays/prod` עם `HPA`, `PDB` ו-`NetworkPolicies`):

```powershell
# פריסה מקומית מלאה ל-namespace devworkspace-ops-crew (Docker Desktop K8s)
.\infra\k8s\scripts\deploy-local.ps1
kubectl -n devworkspace-ops-crew get pods -w
```

---

## 📱 בוט Telegram, קול ואוואטר Simli

`notification-service` פועל ב-`Long Polling` (`TELEGRAM_POLLING_ENABLED=true`) — **אין צורך ב-`ngrok`**. הוסף `TELEGRAM_BOT_TOKEN` ו-`TELEGRAM_CHAT_ID` לקובץ `.env` והפעל מחדש את השירות.

| פקודה / שימוש | פעולה |
| :--- | :--- |
| **טקסט חופשי / הודעה קולית** | מפעיל את צוות הסוכנים לביצוע מיידי או הצעת פעולת `HITL` |
| `/schedule <זמן/Cron> <משימה>` | תזמון משימה קבועה (למשל `08:30`, `60m`, או ביטוי `Cron`) |
| `/weather [עיר \| ערים \| aqi \| fire]` | תחזית מהירה מ-`Tomorrow.io` (ברירת מחדל: ראשון לציון + `AQI`) |
| `/ops status \| cost \| market \| restart <svc>` | שליטת מובייל 24/7 (`restart` מוגבל `admin` + `CRITICAL` HITL) |
| `/pending`, `/edit <id>`, `/jobs`, `/clear` | ניהול תור אישורים (עם `PDF` + מייל באישור), תזמונים וזיכרון שיחה |
| `/voice`, `/avatar` | הפעלת מענה קולי בעברית (`edge-tts`) ופתיחת אוואטר `Simli` |

---

## 🧪 בדיקות, Evals ו-Postman

כל הבדיקות רצות באופן מבודד ומהיר ללא תלות בשרתים חיצוניים:

| מדד איכות | תוצאה מאומתת |
| :--- | :---: |
| **`Pytest` Unit & Integration** | **`288` Passing (`0` Failed)** |
| **`Agents Evals` (`--strict`)** | **`67/67` Passing (`100%`)** |
| **Live Runtime & K8s Health Audit** | **`22/22` Passing** |
| **`Ruff` Lint & Format** | **`0` Errors** |
| **Postman Collection v3** | **`14` תיקיות • `72` בקשות** (`postman/collections/devworkspace-ops-crew/`) |

```bash
# טסטים יחידתיים ואינטגרטיביים
uv run --with-requirements requirements.txt pytest tests/ -v

# Agents Evals (דטרמיניסטי + LLM-as-a-Judge)
uv run --with-requirements requirements.txt python -m evals.runner --mode deterministic --strict
uv run --with-requirements requirements.txt python -m evals.runner --mode live --compare-baseline

# בדיקות איכות, Docker Compose ו-Kustomize
uvx ruff check .
docker compose config -q
kubectl kustomize infra/k8s/overlays/local > /dev/null
```

---

## 📂 מבנה הפרויקט

```text
devworkspace-ops-crew/
├── docker-compose.yml       # 10 מיקרוסרוויסים + תשתיות (Postgres, MongoDB, Kafka, ES, Redis, Tempo, Prom, Grafana)
├── .env.example             # תבנית משתני סביבה (ללא סודות)
├── shared/                  # ספריות משותפות: Auth, Kafka EventBus (26 Topics), Observability, Schemas, Weather Client
├── services/                # 10 המיקרוסרוויסים (api_gateway, auth, hitl, rag, ops_agent, search, scheduler, notification, mcp_server, audit)
├── evals/                   # 67 תרחישי Agents Evals (דטרמיניסטיים + LLM-as-a-Judge)
├── infra/                   # Kubernetes (Kustomize base/local/prod), Grafana Dashboards, Prometheus Alerts, Postgres Init
├── postman/                 # אוסף Postman v3 מלא בעברית (14 תיקיות, 72 בקשות)
└── tests/                   # 288 טסטים יחידתיים ואינטגרטיביים
```
