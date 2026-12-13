<div align="center">

# 🚀 DevWorkspace Ops Crew

**פלטפורמת Multi-Agent אוטונומית ומאומתת לניהול הנדסה, סביבת עבודה, פיננסים ו-Life-Ops**
`10 מיקרוסרוויסים` · `29 סוכני Agno 2.5+` · `27 כלי MCP Gateway` · `40 מחברי MCP Read-Only` · `30 נושאי Kafka` · `A2A v1.0.1 + DBOS`

[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-10%20Microservices-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Agno 2.5+](https://img.shields.io/badge/Agno%202.5%2B-29%20Agents%20%2B%2027%20MCP%20Tools-6366F1?style=for-the-badge)](https://github.com/agno-agi/agno)
[![Phase 11](https://img.shields.io/badge/Phase%2011-40%20Read--Only%20MCPs-0284C7?style=for-the-badge)](#phase-11)
[![Phase 10](https://img.shields.io/badge/Phase%2010-Verified%20Autonomy-059669?style=for-the-badge)](#phase-10)
[![Pytest](https://img.shields.io/badge/Pytest-382%20Passing-22C55E?style=for-the-badge&logo=pytest&logoColor=white)](#verification)
[![Evals](https://img.shields.io/badge/Evals-80%2F80%20Strict%20%2B%20Red--Team-8B5CF6?style=for-the-badge)](#verification)
[![200-LOC Gate](https://img.shields.io/badge/200--LOC%20Gate-0%20Violations-10B981?style=for-the-badge)](#verification)
[![Ruff](https://img.shields.io/badge/Lint-Ruff%20Clean-D7FF64?style=for-the-badge&logo=ruff&logoColor=black)](#verification)
[![Grafana](https://img.shields.io/badge/Grafana-28%20Panels%20%2B%20Tempo-E6522C?style=for-the-badge&logo=grafana&logoColor=white)](#architecture)
[![Kubernetes](https://img.shields.io/badge/Docker%20%26%20K8s-Kustomize%20Ready-2496ED?style=for-the-badge&logo=kubernetes&logoColor=white)](#quickstart)

[סקירה כללית](#overview) • [שלב 11](#phase-11) • [שלב 10](#phase-10) • [ארכיטקטורה](#architecture) • [מיקרוסרוויסים](#services) • [סוכנים ו-MCP](#agents-mcp) • [Telegram וקול](#telegram) • [הפעלה מהירה](#quickstart) • [אימות ו-Evals](#verification)

</div>

---

<a id="overview"></a>

## ✨ סקירה כללית ומדדי מערכת

`DevWorkspace Ops Crew` מאחדת אוטומציה יומיומית של **Gmail**, **Google Drive**, **Google Calendar**, **GitHub**, **Jira**, **Notion**, **Slack**, **SRE**, **AppSec**, **FinOps**, **Finance & Markets** ו-**Life-Ops** מעל ארכיטקטורת מיקרוסרוויסים מונחית-אירועים (`Event-Driven`).

כל פעולת קריאה עוברת דרך **MCP Read-Only Allowlists + MCP Security Firewall**, וכל פעולת כתיבה מנותבת דרך שער אישורים אנושי (**`HITL v2`**) עם Policy Engine (`LOW` / `MEDIUM` / `HIGH` / `CRITICAL`), תיעוד בלתי-משתנה ב-`MongoDB 7` ו-`PostgreSQL 16`, ואישור בלחיצת כפתור או בהודעה קולית מ-**Telegram**, **WhatsApp Cloud API** או **Slack**.

| מדד פלטפורמה | ערך מאומת (Phase 11) |
| :--- | :--- |
| **מיקרוסרוויסים** | **`10`** (`api-gateway` + `9` שירותי ליבה ב-`FastAPI`) |
| **צוות סוכנים (`Agno 2.5+`)** | **`29` סוכנים** (`OpsSupervisor` במצבי `route`/`tasks` + `FastOpsAgent` + `27` סוכנים מומחים) |
| **Unified MCP Gateway** | **`27` כלי MCP פנימיים** (`JSON-RPC 2.0`, MCP Prompts, Dynamic Resources, RBAC) |
| **מחברי MCP חיצוניים** | **`40` מחברי Read-Only** (`26` ליבה + `14` חדשים ב-Phase 11) מוגני Allowlists, `MCPFirewall` ו-`<untrusted_data>` |
| **אפיק אירועים (`Kafka KRaft`)** | **`30` נושאי Kafka** (`ALL_TOPICS`) + `ops.dlq` + `W3C traceparent` |
| **איכות, אבטחה וניטור** | **`382` טסטים** · **`80/80` Evals** (`--strict`) · **`0` חריגות `200 LOC`** · **`28` פאנלי Grafana** · **`15` תיקיות Postman** |

---

<a id="phase-11"></a>

## 🔌 שלב 11 — הרחבת מערך ה-MCP (Tracks 1–4: 14 מחברי Read-Only חדשים)

שלב 11 מרחיב את יכולות הצוות ל-**`40` מחברי MCP חיצוניים** בארבעה מסלולים מודולריים (`<= 200 LOC` למודול), עם אכיפת `Read-Only` קשיחה (`PermissionError` על כל כלי כתיבה), בידוד `<untrusted_data>`, תקציב פלט `@budget_tool_output()`, ו-Offline Fallbacks דטרמיניסטיים ל-CI:

| מסלול | מודול (`<= 200 LOC`) | מחברים נכללים | חיווט סוכנים ותמיכה חיה |
| :--- | :--- | :--- | :--- |
| **Phase 11A — DevOps, Browser & SRE** | `mcp_connectors_devops.py` (`DevOpsMCPBundle`) | `Context7`, `Playwright`, `Sentry`, `Docker` | `FastOpsAgent`, `IncidentSREAgent` (`sentry` + `docker` stacktraces & logs) |
| **Phase 11B — Design, Product & Social** | `mcp_connectors_social_product.py` (`SocialProductMCPBundle`) | `Figma` (`OAuth HTTP` + `PAT stdio` מותקן מראש ב-Docker), `Linear`, `Telegram`, `Threads`, `Discord`, `Reddit` | `FastOpsAgent`, `CreativeAndBrandStudioAgent`, `GitHubDevOpsAgent`, `ExecutiveChiefOfStaffAgent`, `CRMAndFollowUpAgent`, `DeepResearchAndMarketAgent` |
| **Phase 11C — Travel, Health & News** | `mcp_connectors_travel_health.py` (`TravelHealthMCPBundle`) | `Flights` (`Amadeus`/`Kiwi`), `Strava`, `Garmin`, `RSS`/`HN`/`ArXiv` | `FastOpsAgent`, `VacationAndStayPlannerAgent` (ליד `Airbnb`/`Maps`/`Weather`), `ExecutiveChiefOfStaffAgent` |

---

<a id="phase-10"></a>

## 🛡️ שלב 10 — Enterprise Hardening, Verified Autonomy & Intelligence

שלב 10 מקשיח את כלל המערכת לרמת Production מאומתת מקצה לקצה:

| יכולת | מודולים / נקודות קצה | תיאור הנדסי |
| :--- | :--- | :--- |
| **📏 200-LOC CI Gate** | `scripts/check_line_limits.py`, `.github/workflows/ci.yml` | שער CI קשיח האוכף תקרת `<= 200` שורות על כל קובץ `.py` תחת `services/`, `shared/` ו-`evals/` (`0` חריגות). |
| **🔥 MCP Security Firewall** | `ops_agent_service/mcp_firewall.py` | אימות חתימת `SHA-256` לסכמות כלים, זיהוי **Tool Poisoning** ו-**Rug Pull**, וחסימת כלים לא-מורשים לפני הרצה. |
| **🧪 Sandboxed CI Healer** | `ops_agent_service/sandbox_runner.py`, `ci_healer.py` | אימות תיקוני CI בסביבת Sandbox מבודדת (`E2B` / `Docker` / `Mock`) לפני הצעת Patch PR ב-HITL. |
| **⏪ Extended HITL Rollback & `/approve_low`** | `hitl_service/rollback_handlers_ext.py`, `POST /api/v1/hitl/actions/batch-approve`, `batch_commands.py` | הרחבת מנגנוני Rollback מפצים, אישור אצווה מאובטח לפעולות `LOW` בלבד ופקודת `/approve_low` בטלגרם. |
| **🌐 Bilingual RAG & Reranker** | `rag_service/bilingual_terms.py`, `query_rewriter.py`, `search_service/reranker.py` | שכתוב שאילתות ודירוג מחדש דו-לשוני (`עברית ↔ אנגלית`) מעל Hybrid RRF (`ChromaDB` + `Elasticsearch`) עם CRAG. |
| **⚡ Dense Semantic Cache** | `ops_agent_service/semantic_cache_embedder.py`, `semantic_cache.py` | מטמון וקטורי צפוף עם בידוד קשיח לפי `tenant_id` וניקוי תלוי-מסמכים דרך `rag.documents.updated`. |
| **🕸️ Persistent Bi-Temporal KG + BFS** | `ops_agent_service/kg_store.py`, `knowledge_graph.py`, `Alembic 002` | התמדת גרף הידע הדו-זמני ב-PostgreSQL (`kg_edges`, תשאול `as_of`) וחישוב **Blast Radius** באמצעות Multi-Hop BFS. |
| **🧠 ModelRouter Context Cache & EWMA** | `ops_agent_service/model_router_cache.py`, `model_router.py` | מטמון קונטקסט, ניתוב אדפטיבי מבוסס ממוצע נע (`EWMA`), Circuit Breaker ו-Model Fallback אוטומטי. |
| **🔀 Playbook DAG Compiler & `/playbook`** | `ops_agent_service/playbook_compiler.py`, `playbook_runner.py`, `POST /api/v1/playbooks/compile` | הידור הוראות בשפה טבעית ל-DAG דטרמיניסטי בר-ביצוע עם תמיכת `DBOS` ופקודת `/playbook` בטלגרם. |
| **📋 Service Catalog & Scorecards** | `ops_agent_service/service_catalog.py`, `mcp_server_service/tools_catalog.py`, `GET /api/v1/catalog/scorecards` | קטלוג שירותים, ציוני מוכנות ובריאות (Scorecards) ו-`3` כלי MCP Gateway חדשים (**`27` כלים סה"כ**). |
| **🎙️ Smart Hebrew Voice Summarizer** | `notification_service/services/voice_summarizer.py`, `voice_reply.py`, `voice_briefing.py` | זיקוק תשובות ארוכות ותדריכי בוקר לסיכום קולי קולח בעברית באורך `25–35` שניות. |
| **⚖️ Adversarial Consensus** | `ops_agent_service/adversarial_consensus.py` | אימות צולב מרובה-סוכנים (Proposer מול Critic) להחלטות SRE ו-Finance עם סף ביטחון קשיח (`0.65`). |
| **🎯 Nightly Red-Team Fuzzer** | `evals/redteam_fuzzer.py`, `.github/workflows/evals_nightly.yml` | פאזינג אבטחה לילי נגד Indirect Prompt Injection, Tool Shadowing, דליפת PII ו-MCP Rug Pull. |

---

<a id="architecture"></a>

## 🏗️ ארכיטקטורת המערכת

```mermaid
flowchart TB
    subgraph Clients["Clients & External Triggers"]
        USER["Browser / Swagger / Postman (15 Folders)"]
        MOBILE["Telegram (Voice + /playbook + /approve_low + /ops) • WhatsApp • Slack"]
        EXTERNAL["External MCP / A2A v1.0.1 Clients"]
        HOOKS["GitHub HMAC • Gmail Pub/Sub • Alertmanager • WhatsApp"]
    end

    subgraph Edge["Unified Edge Layer"]
        GW["api-gateway :8000<br/>JWT + RBAC • A2A v1.0.1 (JWS + SSE) • Rate Limit • Webhooks • Simli Avatar"]
    end

    subgraph Services["9 Backend Microservices (10 Total with Gateway)"]
        AUTH["auth-service :8001<br/>Google OAuth 2.0 • JWT • Token Refresh"]
        HITL["hitl-service :8002<br/>HITL v2 Policy Engine • Batch Approve • Extended Rollback • Write Handlers"]
        RAG["rag-service :8003<br/>Bilingual RAG • Parent-Child Chunks • SHA-256 Sync • ChromaDB"]
        OPS["ops-agent-service :8004<br/>29 Agno Agents • MCP Firewall (26 MCPs) • CI Sandbox • Playbooks • KG BFS • Consensus"]
        SEARCH["search-service :8015 -> :8005<br/>Hybrid RRF • Bilingual Reranker • Audit Reports"]
        SCHED["scheduler-service :8006<br/>PostgreSQL Cron • Operator, Life-Ops & Finance Jobs"]
        NOTIF["notification-service :8007<br/>Telegram Smart Voice (25-35s), /playbook, /approve_low, /ops, /weather • WhatsApp • Slack"]
        MCPSRV["mcp-server-service :8008<br/>Unified MCP Gateway (JSON-RPC 2.0 • Prompts • Resources • 27 Tools)"]
        AUDIT["audit-service :8009<br/>MongoDB Immutable Audit • Self-Improving HITL Loop • Time-Travel Replay"]
    end

    subgraph Data["Data, Messaging & Observability"]
        PG[("PostgreSQL 16 :5432<br/>auth_db • hitl_db • scheduler_db • dbos • Alembic 002")]
        MONGO[("MongoDB 7 :27017<br/>domain_events • agent_runs")]
        KAFKA{{"Apache Kafka KRaft :9092/:29092<br/>30 Topics (ALL_TOPICS) + ops.dlq • Kafka UI :8080"}}
        CHROMA[("ChromaDB<br/>SPEC RAG + learned_ops_memory")]
        ES[("Elasticsearch 8.15 :9200<br/>ops-specs • ops-events")]
        REDIS[("Redis 7 :6379<br/>Rate Limit • Dense Semantic Cache • Session Memory")]
        OBS["Prometheus :9090 • Tempo :3200 • Grafana :3000 (28 Panels)"]
    end

    USER --> GW
    HOOKS --> GW
    EXTERNAL --> MCPSRV
    EXTERNAL --> GW
    MOBILE <--> NOTIF

    GW --> AUTH & HITL & RAG & OPS & SEARCH & SCHED & NOTIF & MCPSRV & AUDIT
    GW --> REDIS & KAFKA

    AUTH --> PG & KAFKA
    HITL --> PG & KAFKA
    RAG --> CHROMA & KAFKA
    OPS --> REDIS & HITL & RAG & SEARCH & PG
    OPS <--> KAFKA
    SEARCH --> ES & RAG
    KAFKA --> SEARCH & NOTIF & AUDIT
    SCHED --> PG & OPS & RAG & KAFKA
    NOTIF --> HITL
    AUDIT --> MONGO & OPS
    OBS -.-> GW & AUTH & HITL & RAG & OPS & SEARCH & SCHED & NOTIF & MCPSRV & AUDIT
```

---

<a id="services"></a>

## 🧩 קטלוג מיקרוסרוויסים ותשתיות

### 10 המיקרוסרוויסים

| שירות | פורט (`Host → Container`) | תפקיד עיקרי | אחסון ותשתית |
| :--- | :---: | :--- | :--- |
| **`api-gateway`** | `8000 → 8000` | Proxy אחיד, `JWT` + `RBAC`, Rate Limit, **A2A v1.0.1** (`JWS` + `SSE`), Webhooks (`GitHub`/`Gmail`/`Alertmanager`/`WhatsApp`), אוואטר `Simli` ו-`Playbooks`/`Catalog` Routes | `Redis` + `Kafka` |
| **`auth-service`** | `8001 → 8001` | `Google OAuth 2.0` (`Gmail`/`Drive`/`Calendar`), הנפקת `JWT` (`role` + `tenant_id`), רענון טוקנים ובידוד טוקני MCP | `PostgreSQL` (`auth_db`) + `Kafka` |
| **`hitl-service`** | `8002 → 8002` | שער אישורים **`HITL v2`** (`LOW`–`CRITICAL`), `Batch Approve` ל-`LOW`, `Edit`, `Idempotency`, `TTL`, `Extended Rollback` ו-Async Write Handlers | `PostgreSQL` (`hitl_db`) + `Kafka` |
| **`rag-service`** | `8003 → 8003` | אינדוקס `SPEC` ב-Parent-Child Chunking, סנכרון אינקרמנטלי (`SHA-256`), שכתוב שאילתות דו-לשוני וניקוי מטמון דרך Kafka | `ChromaDB` + `Kafka` |
| **`ops-agent-service`** | `8004 → 8004` | **29 סוכני `Agno 2.5+`**, **MCP Security Firewall** (`26` מחברים), **Sandboxed CI Healer**, **Playbook DAG Compiler**, **Service Catalog**, **Adversarial Consensus**, **Dense Semantic Cache**, **KG BFS**, **DBOS** ו-**Event Swarms** | `Redis` + `PostgreSQL` + `ChromaDB` + `Kafka` |
| **`search-service`** | `8015 → 8005` | צרכן Kafka בזמן אמת ל-Elasticsearch, חיפוש טקסט מלא וחיפוש היברידי (`RRF` + **Bilingual Reranker** + Citations) | `Elasticsearch 8.15` + `Kafka` |
| **`scheduler-service`** | `8006 → 8006` | מתזמן `5-field Cron` מתמיד: משימות ליבה, `5` זרימות Operator 24/7, `4` עבודות Life-Ops ו-`3` עבודות Finance & Morning Voice Briefing | `PostgreSQL` (`scheduler_db`) + `Kafka` |
| **`notification-service`** | `8007 → 8007` | בוט `Telegram` (Long Polling + Smart Voice `25–35s` + `/playbook`, `/approve_low`, `/ops`, `/weather` + קישורי Canva/PDF), `WhatsApp Cloud API` ו-`Slack` | `Redis` + `HTTP` + `Kafka` |
| **`mcp-server-service`** | `8008 → 8008` | **Unified MCP Gateway** (`JSON-RPC 2.0` + REST) החושף **`27` כלי MCP** (ליבה, SRE/AppSec, Life-Ops, Finance, Catalog/Blast-Radius/Playbooks), Prompts ו-Dynamic Resources תחת RBAC | `PostgreSQL` (Read-Only) + `HTTP` |
| **`audit-service`** | `8009 → 8009` | צרכן Kafka פאסיבי על `30` נושאים (`ALL_TOPICS`), ביקורת בלתי-משתנה, **Self-Improving HITL Loop**, דוחות Aggregation, **Time-Travel Replay** וייצוא `Eval JSONL` | `MongoDB 7` + `Kafka` |

<details>
<summary><b>🗄️ שירותי תשתית (Docker Compose & Kubernetes)</b></summary>

| תשתית | פורט | תפקיד |
| :--- | :---: | :--- |
| **`postgres`** | `5432` | `PostgreSQL 16` עם `auth_db`, `hitl_db`, `scheduler_db`, `dbos` ומיגרציות `Alembic` (`001`–`002`: `kg_edges`, `playbooks`, `mcp_tool_pins`) |
| **`mongodb`** | `27017` | `MongoDB 7` לאירועי ביקורת (`domain_events`), ריצות סוכנים (`agent_runs`) ודוחות Aggregation |
| **`kafka` + `kafka-ui`** | `29092` / `8080` | `Apache Kafka 3.8 (KRaft)` עם **`30` נושאים** (`ALL_TOPICS`) + `ops.dlq` וממשק ניהול `Kafka UI` |
| **`elasticsearch`** | `9200` | אשכול `Elasticsearch 8.15` לאינדקסים `ops-specs` ו-`ops-events` |
| **`redis`** | `6379` | Rate Limiting, **Dense Semantic Cache** (`tenant_id`), Debouncing (`60s`), מטמון מזג אוויר (`15m`) וזיכרון שיחה |
| **`tempo` / `prometheus` / `grafana`** | `3200` / `9090` / `3000` | OpenTelemetry Tracing, איסוף `/metrics` + התראות `alert_rules.yml` ודשבורד **`ops_crew_overview.json` (`28` פאנלים)** |
| **`cloudflared`** | — | מנהרת HTTPS אוטומטית עם סנכרון כתובת דינמי עבור **Simli Telegram Mini App** (`infra/k8s/base/infra/cloudflared.yaml`) |

</details>

---

<a id="agents-mcp"></a>

## 🤖 צוות הסוכנים (29 סוכנים) וחיבורי MCP

> [!IMPORTANT]
> **עקרון בטיחות (`Read-Only MCP` + `MCP Firewall` + `HITL Gate`):** לכל סוכן גישת קריאה בלבד מוגנת ב-`SHA-256` Allowlist ובידוד `<untrusted_data>`. כל פעולת כתיבה מופקדת ב-`hitl-service` ומבוצעת רק לאחר אישור אנושי (למעט אישור אצווה מפורש ל-`LOW` דרך `/approve_low`).

### הרכב צוות הסוכנים (`29` סוכני `Agno 2.5+`)

| קבוצה | כמות | סוכנים מרכזיים |
| :--- | :---: | :--- |
| **תזמור ומצב מהיר** | `2` | `OpsSupervisor` (`mode="route"` חסכוני ב-RPM + `mode="tasks"` רב-סוכני) · `FastOpsAgent` (מסלול מהיר לטלגרם) |
| **ליבת סביבת עבודה** | `5` | `GmailAgent` · `DriveLibrarianAgent` · `GoogleCalendarAgent` · `GitHubDevOpsAgent` · `CodeReviewAgent` |
| **הנדסה ו-SRE אוטונומי** | `7` | `IncidentSREAgent` · `AppSecTriageAgent` · `FalsifierAgent` · `FinOpsTokenGuardianAgent` · `SpecDriftAndDocsAgent` · `ReleaseCaptainAgent` · `MeetingIntelAgent` |
| **Personal, Business & Lifestyle** | `13` | Notion, Slack, Todoist, YouTube, Canva, Airbnb, Tomorrow.io Weather, Spotify, CRM (`HubSpot`/`monday.com`), קבלות ונסיעות |
| **Finance & Markets Intelligence** | `2` | `MarketAndPortfolioWatcherAgent` (`Tiingo` + `USD/ILS`, סף `>=3%`) · `ExpenseAndCashflowAnalystAgent` (`Coupler.io` + `Stripe` + `Gmail`, סף `>15%`) |

### חיבורי MCP פעילים ומאומתים (`Kubernetes` + `Telegram`)

| שירות / שרת | פרוטוקול חיבור | כלים ויכולות עיקריות |
| :--- | :--- | :--- |
| **Unified MCP Gateway** | `HTTP JSON-RPC 2.0` (`:8008`) | **`27` כלי MCP פנימיים**: RAG, Hybrid Search, GitHub, SRE, AppSec, Life-Ops, Finance, **Service Catalog, Blast Radius & Playbooks** |
| **Tiingo Finance & Jira Cloud** | `stdio` (`tiingo_mcp_server.py`, `jira_mcp_server.py`) | מניות, קריפטו, `USD/ILS` חי, חדשות פיננסיות, ושאילתות פרויקטים/Issues ב-Jira Cloud |
| **Tomorrow.io Weather MCP App** | `streamable-http` (ללא מפתח API) | `9` כלי `tio_mcp_apps_*` (תחזית, `AQI`, מזהמים, אבקנים, סיכון שריפות `FWI`) + מטמון Redis (`15m`) |
| **Notion · Slack · Todoist · Airbnb · Postgres** | `stdio` (Read-Only + `MCPFirewall`) | חיפוש דפי Notion, ערוצי Slack, משימות Todoist, חיפוש לינה ב-Airbnb ושאילתות `SELECT` בלבד ב-PostgreSQL |
| **GitHub · Canva · Figma · Spotify · YouTube · Google** | `stdio` / `OAuth 2.0` / `PAT` / `REST` | קריאה חיה (כולל `figma-developer-mcp` מותקן מראש ב-Image) + פעולות כתיבה מוגנות `HITL` (קישורי Canva/PDF בטלגרם) |
| **Phase 11 Tracks (DevOps · Social · Travel/Health)** | `stdio` / `streamable-http` (Read-Only Allowlists) | `Context7`, `Playwright`, `Sentry`, `Docker`, `Linear`, `Telegram`, `Threads`, `Discord`, `Reddit`, `Flights`, `Strava`, `Garmin`, `RSS` |

<details>
<summary><b>🌐 נקודות קצה מרכזיות ב-API Gateway (:8000)</b></summary>

| תחום | מתודה ונתיב | תיאור |
| :--- | :--- | :--- |
| **Health & Docs** | `GET /health` · `GET /metrics` · `GET /docs` | בדיקת בריאות מאוחדת (`10` שירותים), מדדי Prometheus ו-Swagger UI |
| **Auth** | `GET /api/v1/auth/google/login` · `POST /api/v1/auth/google/refresh` | Google OAuth 2.0, הנפקת JWT (`role` + `tenant_id`) ורענון טוקנים |
| **Ops & Phase 10** | `POST /api/v1/ops/run` · `POST /api/v1/ops/run/stream` · `POST /api/v1/playbooks/compile` · `GET /api/v1/catalog/scorecards` | הרצת סוכנים (SSE), הידור Playbook DAG וציוני Service Catalog |
| **Knowledge & Memory** | `GET /api/v1/ops/learnings` · `GET /api/v1/ops/graph/neighbors` | שליפת Agno Learned Memory ותשאול Bi-Temporal Knowledge Graph (`as_of`) |
| **HITL v2** | `GET /api/v1/hitl/pending` · `POST /api/v1/hitl/{id}/decide` · `PATCH /api/v1/hitl/{id}` · `POST /api/v1/hitl/actions/batch-approve` | ניהול תור אישורים, עריכה, Rollback ואישור אצווה ל-`LOW` |
| **RAG & Search** | `POST /api/v1/rag/ingest` · `GET /api/v1/search/hybrid?q=...` | אינדוקס `SPEC` וחיפוש היברידי דו-לשוני (`RRF` + Reranker) |
| **MCP & A2A v1.0.1** | `POST /api/v1/mcp-server/rpc` · `GET /api/v1/mcp-server/tools` · `GET /.well-known/agent-card.json` · `POST /api/v1/a2a/tasks` | שער MCP אחוד (`27` כלים) וכרטיס סוכן A2A חתום JWS + משימות SSE |
| **Audit & Replay** | `GET /api/v1/audit/traces/{trace_id}` · `GET /api/v1/audit/analytics/summary` · `POST /api/v1/audit/replay/{run_id}` | ציר זמן מאוחד, Aggregation ב-MongoDB, שחזור ריצה וייצוא JSONL |
| **Webhooks** | `POST /api/v1/webhooks/{github,gmail,alertmanager,whatsapp}` | קליטת אירועים מאומתי `HMAC-SHA256` / Token בזמן אמת |

</details>

---

<a id="telegram"></a>

## 📱 בוט Telegram, מענה קולי חכם ואוואטר Simli

שירות `notification-service` מפעיל **`getUpdates` Long Polling** (`TELEGRAM_POLLING_ENABLED=true`) ללא צורך ב-`ngrok`, ותומך במשימות חופשיות, הודעות קוליות, צילומי מסך, הפקת `PDF` ל-Drive באישור, קישורי Canva HITL ישירים ומענה קולי חכם בעברית (`25–35` שניות באמצעות `Smart Hebrew Voice Summarizer` + `he-IL-HilaNeural`).

| פקודה בטלגרם | תיאור ודוגמה |
| :--- | :--- |
| **טקסט חופשי / קול / תמונה** | הרצה מיידית דרך `FastOpsAgent` / `OpsSupervisor` (כולל תמלול קולי ופתיחת Issues מצילומי מסך) |
| **`/playbook <תיאור>`** | *(שלב 10)* הידור תיאור בשפה טבעית ל-Playbook DAG רב-שלבי והרצתו תחת בקרת HITL |
| **`/approve_low`** | *(שלב 10)* אישור אצווה מהיר לכל פעולות ה-HITL הממתינות ברמת סיכון `LOW` בלבד |
| **`/ops status\|cost\|market\|restart <svc>`** | בדיקת בריאות שירותים, עלויות LLM, שוק/מט"ח ואתחול שירות (`admin` RBAC + `CRITICAL` HITL) |
| **`/weather [עיר \| ערים \| aqi \| fire]`** | תחזית `Tomorrow.io` (`5` מצבים, ברירת מחדל ראשון לציון, השוואת `2–6` ערים, `AQI`/אבקנים וסיכון שריפות) |
| **`/schedule <זמן/Cron> <משימה>`** | תזמון קבוע ב-PostgreSQL (למשל `/schedule 08:30 בריף בוקר` או `/schedule 0 9 * * 0-4 סקור PRs`) |
| **`/jobs` · `/trigger <id>` · `/deletejob <id>`** | ניהול והפעלה ידנית של משימות מתוזמנות |
| **`/pending` · `/edit <id>` · `/email`** | ניהול תור `HITL v2` עם כפתורי `Approve / Edit / Reject` והתראות מייל |
| **`/voice` · `/avatar` · `/clear` · `/help`** | הדלקה/כיבוי של מענה קולי, פתיחת אוואטר **Simli WebRTC Mini App** (`GET /avatar`), איפוס זיכרון ועזרה |

---

<a id="quickstart"></a>

## 🚀 הפעלה מהירה: Docker Compose ו-Kubernetes

### 🐳 Docker Compose (פיתוח מקומי)

```bash
# 1. הכנת משתני סביבה (נדרש GOOGLE_API_KEY; שאר הערוצים עובדים ב-dry_run אם לא הוגדרו)
cp .env.example .env

# 2. הרמת כל 10 המיקרוסרוויסים ותשתיות הנתונים והניטור
docker compose up -d --build

# 3. אימות בריאות וכרטיס A2A
curl http://127.0.0.1:8000/health
curl http://127.0.0.1:8000/.well-known/agent-card.json
```

| ממשק מקומי | כתובת | שימוש |
| :--- | :--- | :--- |
| **API Gateway / Swagger UI** | `http://127.0.0.1:8000/docs` | תיעוד ובדיקת כלל `10` המיקרוסרוויסים |
| **Simli Voice Avatar UI** | `http://127.0.0.1:8000/avatar` | ממשק אוואטר מדבר בעברית (`WebRTC` / מובנה) |
| **Grafana (`28` Panels)** | `http://127.0.0.1:3000` | דשבורד `ops_crew_overview.json` (`admin` / `admin`) |
| **Prometheus / Tempo** | `http://127.0.0.1:9090` / `:3200` | מדדי `/metrics`, כללי התראה ו-Distributed Traces |
| **Kafka UI (`30` Topics)** | `http://127.0.0.1:8080` | מעקב Topics, Consumer Groups ו-`ops.dlq` |

### ☸️ Kubernetes (`Kustomize` — Namespace `devworkspace-ops-crew`)

תצורת Kubernetes מלאה זמינה תחת `infra/k8s/` עם `base/`, `overlays/local/` ו-`overlays/prod/` (`HPA`, `PDB`, `NetworkPolicies`, `Alembic initContainers` ו-`cloudflared` URL Auto-Sync):

```powershell
# בניית 10 התמונות, סנכרון Secrets מ-.env ופריסה ל-Docker Desktop Kubernetes:
.\infra\k8s\scripts\deploy-local.ps1

# מעקב אחר ה-Pods והשירותים:
kubectl -n devworkspace-ops-crew get pods -w

# אימות מניפסטים של Kustomize (ללא צורך באשכול חי):
kubectl kustomize infra/k8s/overlays/local > $null
kubectl kustomize infra/k8s/overlays/prod > $null
```

---

<a id="verification"></a>

## 🧪 שערי איכות, בדיקות ו-Postman

כלל הבדיקות רצות באופן מבודד ודטרמיניסטי (ללא תלות בשירותי רשת חיצוניים):

| שער איכות (`Verification Gate`) | תוצאה מאומתת |
| :--- | :---: |
| **`Pytest` Unit & Integration Suite** | **`349` Passing (`0` Failed)** |
| **`Agents Evals` Deterministic Gate** (`--strict`) | **`80/80` Passing (`100%`)** |
| **`Nightly Red-Team Fuzzer`** (`evals/redteam_fuzzer.py`) | **Active (`5` Attack Categories)** |
| **`200-Line Ceiling CI Gate`** (`scripts/check_line_limits.py`) | **`0` Violations** |
| **`Ruff` Lint Check** | **`0` Errors** |
| **`Grafana` & `Postman`** | **`28` Panels · `15` Postman Folders** |

```bash
# 1. שער תקרת 200 שורות למודולי Python
python scripts/check_line_limits.py

# 2. בדיקת Lint עם Ruff
uvx ruff check app shared services evals tests scripts

# 3. הרצת כלל 349 הטסטים
uv run --with-requirements requirements.txt pytest tests/ -v

# 4. הרצת Agents Evals Gate (80/80 תרחישים דטרמיניסטיים ב---strict)
uv run --with-requirements requirements.txt python -m evals.runner --mode deterministic --strict

# 5. אימות Docker Compose ומניפסטים של Kubernetes
docker compose config -q
kubectl kustomize infra/k8s/overlays/local > /dev/null
kubectl kustomize infra/k8s/overlays/prod > /dev/null
```

> [!NOTE]
> **אוסף Postman (`15` תיקיות):** זמין תחת `postman/DevWorkspace_Ops_Crew_Microservices.postman_collection.json` ו-`postman/collections/devworkspace-ops-crew/` (כולל תיקייה `15 - Enterprise Hardening & Verified Autonomy (Phase 10)` לבדיקת Playbooks, Service Catalog, Batch Approve ו-MCP Firewall).

---

## 📂 מבנה הפרויקט

```text
devworkspace-ops-crew/
├── docker-compose.yml            # 10 מיקרוסרוויסים + Postgres, MongoDB, Kafka, ES, Redis, Tempo, Prom, Grafana
├── scripts/
│   └── check_line_limits.py      # שער CI לאכיפת תקרת <=200 שורות לכל מודול תחת services/, shared/, evals/
├── shared/                       # ספריות משותפות: JWT, RBAC, Tracing, Weather, events_topics.py (30 Topics), schemas_phase7..10.py
├── services/
│   ├── api_gateway/              # :8000 — Proxy, RBAC, Rate Limit, A2A v1.0.1, Webhooks, Simli Avatar, Playbooks & Catalog Routes
│   ├── auth_service/             # :8001 — Google OAuth 2.0, JWT, Token Refresh, Alembic
│   ├── hitl_service/             # :8002 — HITL v2 Policy Engine, Batch Approve, Extended Rollback, Async Write Handlers, Alembic
│   ├── rag_service/              # :8003 — Bilingual RAG, Parent-Child Chunking, SHA-256 Incremental Sync (ChromaDB)
│   ├── ops_agent_service/        # :8004 — 29 Agno Agents, MCP Firewall (26 MCPs), CI Sandbox, Playbooks, Catalog, KG BFS, Consensus
│   ├── search_service/           # :8015->:8005 — Elasticsearch 8.15 + Hybrid RRF & Bilingual Reranker
│   ├── scheduler_service/        # :8006 — Persistent PostgreSQL Cron (Operator, Life-Ops, Finance & Voice Briefing Jobs)
│   ├── notification_service/     # :8007 — Telegram (Smart Voice 25-35s, /playbook, /approve_low, /ops, /weather), WhatsApp, Slack
│   ├── mcp_server_service/       # :8008 — Unified MCP Gateway (JSON-RPC 2.0, Prompts, Dynamic Resources, 27 Tools)
│   └── audit_service/            # :8009 — MongoDB 7 Immutable Audit, Self-Improving HITL Loop, Time-Travel Replay & Eval Export
├── evals/                        # 80/80 Deterministic & Hybrid LLM-as-a-Judge Evals + redteam_fuzzer.py
├── infra/                        # Grafana (28 Panels), Prometheus Alerts, Postgres init, K8s Kustomize (base + local/prod + cloudflared)
├── postman/                      # אוסף Postman (15 תיקיות, כולל Phase 10)
└── tests/                        # 349 טסטים יחידתיים ואינטגרטיביים
```
