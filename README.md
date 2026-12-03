<div align="center">

# 🚀 DevWorkspace Ops Crew

### מערכת Multi-Agent מבוזרת (10 מיקרוסרוויסים + Custom MCP Server + MongoDB Audit & Replay) עם Guardrails, Context Engineering, Agents Evals, Kubernetes, אוואטר Simli ובוט Telegram קולי חי

[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-Microservices-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Agno Multi-Agent](https://img.shields.io/badge/Agno-5%20AI%20Agents%20%2B%20MCP-6366F1?style=for-the-badge&logo=openai&logoColor=white)](https://github.com/agno-agi/agno)
[![Apache Kafka](https://img.shields.io/badge/Apache%20Kafka-KRaft%20%2B%20DLQ-231F20?style=for-the-badge&logo=apachekafka&logoColor=white)](https://kafka.apache.org/)
[![Elasticsearch + ChromaDB](https://img.shields.io/badge/Hybrid%20Search-ES%208.15%20%2B%20ChromaDB%20RRF-005571?style=for-the-badge&logo=elasticsearch&logoColor=white)](https://www.elastic.co/)
[![PostgreSQL 16](https://img.shields.io/badge/PostgreSQL-16%20(3%20DBs)-4169E1?style=for-the-badge&logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![MongoDB 7](https://img.shields.io/badge/MongoDB-7%20(Audit%20%2B%20Replay)-47A248?style=for-the-badge&logo=mongodb&logoColor=white)](https://www.mongodb.com/)
[![Redis 7](https://img.shields.io/badge/Redis-7%20(Memory%20%2B%20Rate%20Limit)-DC382D?style=for-the-badge&logo=redis&logoColor=white)](https://redis.io/)
[![Prometheus & Grafana](https://img.shields.io/badge/Observability-Prometheus%20%2B%20Grafana%20%2B%20Tempo-E6522C?style=for-the-badge&logo=prometheus&logoColor=white)](https://prometheus.io/)
[![Kubernetes & Docker](https://img.shields.io/badge/K8s%20%2B%20Docker-16%20Pods-2496ED?style=for-the-badge&logo=kubernetes&logoColor=white)](https://kubernetes.io/)
[![Simli Avatar & Voice](https://img.shields.io/badge/Telegram-Voice%20%2B%20Simli%20Mini%20App-0EA5E9?style=for-the-badge&logo=telegram&logoColor=white)](#-אוואטר-simli-ומענה-קולי-בעברית-בטלגרם)
[![Tests](https://img.shields.io/badge/Tests-Phase%207%20Verified-22C55E?style=for-the-badge&logo=pytest&logoColor=white)](#-הרצת-טסטים-ובדיקות-איכות)
[![Evals Gate](https://img.shields.io/badge/Agents%20Evals-40%20Scenarios%20%2B%20LLM--Judge-8B5CF6?style=for-the-badge)](#-הרצת-טסטים-ובדיקות-איכות)
[![Ruff](https://img.shields.io/badge/Lint-Ruff%20Clean-D7FF64?style=for-the-badge&logo=ruff&logoColor=black)](#-הרצת-טסטים-ובדיקות-איכות)

[יכולות מרכזיות](#-יכולות-מרכזיות) • [ארכיטקטורה](#-ארכיטקטורת-המערכת) • [קטלוג שירותים](#-קטלוג-מיקרוסרוויסים-ותשתיות) • [צוות הסוכנים](#-צוות-5-הסוכנים-opssupervisor) • [אירועי Kafka](#-ארכיטקטורת-אירועים-kafka--dlq) • [מדריך API](#-נקודות-קצה-מרכזיות-api-gateway--8000) • [הפעלה מהירה](#-הרצה-מהירה-עם-docker-compose) • [חיבור Telegram](#-חיבור-בוט-telegram-אישי-אישור-חי-מ-localhost)

</div>

---

## ✨ יכולות מרכזיות

מערכת `DevWorkspace Ops Crew` מאחדת אוטומציה יומיומית של **Gmail**, **Google Drive**, **Google Calendar** ו-**GitHub** מעל ארכיטקטורת `8` מיקרוסרוויסים מונחית-אירועים (`Event-Driven`), עם אבטחת `Read-Only MCP` ושער אישורים אנושי (`Human-in-the-Loop`) המאפשר אישור או דחייה בלחיצת כפתור ישירות מ-**Telegram** או **Slack**.

| יכולת | תיאור |
| :--- | :--- |
| 🤖 **מצב היברידי: 5 סוכנים + `FastOpsAgent`** | תזמור אוטונומי דרך `OpsSupervisor` (`GmailAgent`, `DriveLibrarianAgent`, `GoogleCalendarAgent`, `GitHubDevOpsAgent`, `CodeReviewAgent`) ל-API, לצד **`FastOpsAgent`** אחוד ומהיר לטלגרם (`OPS_FAST_SINGLE_AGENT_FOR_TELEGRAM=true`) החוסך ~70% בצריכת `RPM` על `gemini-3.5-flash-lite`. |
| 🛡️ **שער אישורים (`HITL`) + `Auto-Execute` חכם** | כל פעולת כתיבה (`gmail_draft`, `drive_move`, `calendar_event_create`, `github_issue`, `github_pr_review`) עוברת דרך `hitl-service` עם תיעוד מלא ב-`PostgreSQL`/`Kafka`, תמיכה באישור אנושי או בביצוע אוטומטי מלא מהצ'אט המורשה בטלגרם, ורענון טוקן `Google OAuth` אוטומטי (`shared/google_auth.py`). |
| 📱 **בוט משימות ותזמון חי ב-`Telegram` & `Slack`** | `notification-service` מאזין ל-`getUpdates` (`message` + `callback_query`) לעבודה חלקה על `localhost` ללא `ngrok` — תומך במשימות חופשיות, `/schedule`, `/jobs`, `/trigger`, `/deletejob`, `/pending`, `/email`, `/clear` וכפתורי `Approve / Edit / Reject`. בכל לחיצה על **`Approve`** מופק אוטומטית דו"ח **`PDF` מעוצב בעברית ל-Google Drive** (`TELEGRAM_PDF_ON_APPROVE_ENABLED=true`) ונשלח **מייל סיכום ל-Gmail** (`TELEGRAM_EMAIL_NOTIFICATIONS_ENABLED=true`) עם הקישור לדרייב. |
| 🧠 **זיכרון שיחה ולמידת העדפות (`Redis`)** | `ops-agent-service` שומר היסטוריית שיחות לפי `session_id` ומאזין ל-`hitl.action.decided` כדי ללמוד העדפות והערות דחייה ולהעשיר פרומפטים עתידיים. |
| ⏰ **מתזמן Cron מתמיד (`PostgreSQL`)** | `scheduler-service` שומר משימות (`scheduled_jobs`) והיסטוריית ריצות (`job_runs`) ב-`scheduler_db`, עם תמיכת `5-field Cron` (כגון `0 8 * * 0-4` לבריף בוקר א׳–ה׳). |
| 🔎 **חיפוש היברידי חכם (`RRF`)** | שילוב `Reciprocal Rank Fusion` בין חיפוש סמנטי (`ChromaDB RAG`) לחיפוש טקסט מלא (`Elasticsearch 8.15`) + אינדוקס בזמן אמת של אירועי Kafka. |
| ⚡ **Webhooks בזמן אמת (`GitHub` & `Gmail`)** | קליטת `GitHub Webhooks` מאומתי `HMAC-SHA256` (כשלון CI / פתיחת PR) והתראות `Gmail Pub/Sub Push` (פענוח Base64) עם פרסום ל-Kafka וטריאז' אוטומטי אופציונלי. |
| 📊 **ניטור מלא (`Observability` + `OpenTelemetry`)** | `X-Correlation-ID` + `W3C traceparent` (`shared/tracing.py`) בכל 9 המיקרוסרוויסים ל-`Grafana Tempo`, מדדי `/metrics` ל-`Prometheus` + `alert_rules.yml`, דשבורדים מוזנים אוטומטית ב-`Grafana` (`ops_crew_overview.json`), `Kafka UI` ו-`Dead Letter Queue` (`ops.dlq`). |
| 🚀 **שלב 5 — Enterprise AI Platform** | **SSE Streaming** (`POST /api/v1/ops/run/stream` + Live Telegram Progress), **Semantic Cache** (`Redis`) + **Model Fallback Router**, **HITL v2** (Policy Engine `LOW/MEDIUM/HIGH`, `PATCH` Edit, `Idempotency-Key`, TTL & Undo), **Telegram Multimodal** (`Voice` & `Screenshots`), **CI Self-Healing** (`ci.diagnosis.ready`), **RAG v2** (`SHA-256` Incremental Sync + Post-RRF Reranker & Citations), **Hybrid Evals** (`LLM-as-a-Judge` + Nightly Regression), ו-**Multi-Tenant RBAC** (`admin`/`developer`/`viewer`). |
| 🕰️ **שלב 6 — Audit & Time-Travel Replay (`MongoDB 7`)** | מיקרוסרוויס #10 (`audit-service :8009`) הצורך פאסיבית את כל אירועי Kafka (`ALL_TOPICS`) אל `MongoDB 7` (`domain_events` + `agent_runs`), חושף ציר זמן מאוחד לפי `trace_id`, דוחות **MongoDB Aggregation** (עלויות, HITL, Guardrails), **Time-Travel Replay** (`dry_run` / `live` + Unified Diff) וייצוא ישיר ל-`evals/datasets/` (`JSONL`), עם אכיפת `RBAC` (`admin`/`developer`) ובידוד `tenant_id`. |
| 🔌 **שלב 5.5 — Unified MCP Gateway (`JSON-RPC 2.0`)** | הפיכת `mcp-server-service :8008` לשער MCP אחוד עבור סוכני `ops-agent-service` (`UnifiedMCPClient`) ולקוחות IDE (`Cursor` / `Claude Code`): תמיכה מלאה ב-**MCP Prompts** (`prompts/list`, `prompts/get`), **Dynamic Resource Templates** (`workspace://specs/{doc_id}`, `workspace://hitl/{action_id}`, `workspace://events/topic/{topic}`), **17 כלי MCP** (כולל 6 כלי SRE ואבטחה משלב 7), אכיפת RBAC ומדדי Prometheus + פאנלי Grafana ייעודיים. |
| 🤖 **שלב 7 — Autonomous Engineering & Ops Platform** | הרחבה ל-**7 סוכנים אוטונומיים חדשים** (`IncidentSREAgent`, `AppSecTriageAgent`, `FalsifierAgent`, `FinOpsTokenGuardianAgent`, `SpecDriftAndDocsAgent`, `ReleaseCaptainAgent`, `MeetingIntelAgent`), **5 משימות פרואקטיביות 24/7** (`operator_sweep_15m`, `pre_meeting_dossier`, `weekly_dlq_postmortem`, `daily_cve_sweep`, `post_deploy_canary`), **Agno Learned Memory** (מוגן HITL), **Tool Output Budgeting** (`4,000` תווים), מצבי צוות **Agno 2.5+** (`route` / `tasks`), **DBOS Transact** (`0%` כפילות צעדים בשחזור מקריסה), שער **A2A v1.0.1** (`/.well-known/agent-card.json` חתום JWS + `/api/v1/a2a/tasks` + SSE), **Bi-Temporal Knowledge Graph** ו-**40 תרחישי Evals**. |

---

## 🏗️ ארכיטקטורת המערכת

```mermaid
flowchart TB
    subgraph Clients["Clients & External Triggers"]
        USER["Browser / Swagger UI / Postman"]
        MOBILE["Telegram & Slack Mobile Bot + HITL"]
        MCPCLIENT["External MCP Clients (Cursor / Claude Code)"]
        HOOKS["GitHub HMAC & Gmail Pub/Sub Webhooks"]
    end

    subgraph Edge["Unified Edge Layer"]
        GW["api-gateway :8000<br/>JWT + Cookie • Redis Rate Limit • Correlation-ID • Webhooks"]
    end

    subgraph Services["9 Backend Microservices"]
        AUTH["auth-service :8001<br/>Google OAuth 2.0 • JWT • Token Refresh"]
        HITL["hitl-service :8002<br/>Approval Queue • Auto-Execute • Live Write Handlers"]
        RAG["rag-service :8003<br/>Semantic SPEC Indexing & Search"]
        OPS["ops-agent-service :8004<br/>5 Agno Agents + FastOpsAgent • Guardrails • ContextMgr • Telemetry"]
        SEARCH["search-service :8015 -> :8005<br/>Hybrid RRF • Full-Text • Audit Reports"]
        SCHED["scheduler-service :8006<br/>Persistent Cron • Job Run History"]
        NOTIF["notification-service :8007<br/>Telegram Task/Schedule Bot • Slack"]
        MCPSRV["mcp-server-service :8008<br/>Unified MCP Gateway (JSON-RPC 2.0 • Prompts • Dynamic Resources • 11 Tools)"]
        AUDIT["audit-service :8009<br/>Immutable Audit • Aggregations • Time-Travel Replay"]
    end

    subgraph Data["Data, Messaging & Observability"]
        PG[("PostgreSQL 16 :5432<br/>auth_db • hitl_db • scheduler_db")]
        MONGO[("MongoDB 7 :27017<br/>domain_events • agent_runs")]
        KAFKA{{"Apache Kafka KRaft :9092/:29092<br/>ALL_TOPICS + ops.dlq • Kafka UI :8080"}}
        CHROMA[("ChromaDB<br/>Vector Store")]
        ES[("Elasticsearch 8.15 :9200<br/>ops-specs • ops-events")]
        REDIS[("Redis 7 :6379<br/>Rate Limit • Session Memory")]
        PROM["Prometheus :9090<br/>Scrapes 10 Services /metrics"]
        GRAF["Grafana :3000<br/>Dashboards & Alerts"]
    end

    USER --> GW
    HOOKS --> GW
    MCPCLIENT --> MCPSRV
    MOBILE <--> NOTIF

    GW --> AUTH
    GW --> HITL
    GW --> RAG
    GW --> OPS
    GW --> SEARCH
    GW --> SCHED
    GW --> NOTIF
    GW --> MCPSRV
    GW --> AUDIT
    GW --> REDIS
    GW --> KAFKA

    AUTH --> PG
    AUTH --> KAFKA
    HITL --> PG
    HITL --> KAFKA
    RAG --> CHROMA
    RAG --> KAFKA
    OPS --> REDIS
    OPS --> HITL
    OPS --> RAG
    OPS --> SEARCH
    OPS <--> KAFKA
    SEARCH --> ES
    SEARCH --> RAG
    KAFKA --> SEARCH
    SCHED --> PG
    SCHED --> OPS
    SCHED --> RAG
    SCHED --> KAFKA
    KAFKA --> NOTIF
    NOTIF --> HITL
    KAFKA --> AUDIT
    AUDIT --> MONGO
    AUDIT --> OPS

    PROM --> GW
    PROM --> AUTH
    PROM --> HITL
    PROM --> RAG
    PROM --> OPS
    PROM --> SEARCH
    PROM --> SCHED
    PROM --> NOTIF
    PROM --> MCPSRV
    PROM --> AUDIT
    PROM --> GRAF
```

---

## 🧩 קטלוג מיקרוסרוויסים ותשתיות

### 10 המיקרוסרוויסים

| שירות | פורט (Host → Container) | תפקיד עיקרי | אחסון ותשתית |
| :--- | :--- | :--- | :--- |
| **`api-gateway`** | `8000 → 8000` | נקודת כניסה אחידה, אימות `JWT` + `HttpOnly Cookie`, אכיפת `RBAC`, `Sliding Window Rate Limiting`, `X-Correlation-ID`, קליטת Webhooks (`GitHub`/`Gmail`), SSE Proxy וניתוב לשירותים | `Redis` (עם `in-memory fallback`) + `Kafka` |
| **`auth-service`** | `8001 → 8001` | `Google OAuth 2.0` (`Gmail`, `Drive`, `Calendar`), הנפקת `JWT` (כולל `role` ו-`tenant_id`), רענון טוקנים (`/google/refresh`) ושמירת טוקני `MCP` מבודדים לכל משתמש | `PostgreSQL` (`auth_db`) + `Kafka` |
| **`hitl-service`** | `8002 → 8002` | תור אישורים אנושי (`HITL v2`: Policy Engine, Edit, TTL, Idempotency, Undo) והרצת `Write Handlers` חיים (`Gmail`, `Drive`, `Calendar`, `GitHub` כולל `github_pr_review`) רק לאחר אישור | `PostgreSQL` (`hitl_db`) + `Kafka` |
| **`rag-service`** | `8003 → 8003` | חלוקת מסמכי `SPEC` למקטעים (`Chunking`), סנכרון אינקרמנטלי (`SHA-256`), אינדוקס וחיפוש סמנטי | `ChromaDB` + `Kafka` |
| **`ops-agent-service`** | `8004 → 8004` | צוות 5 סוכני `Agno` + `FastOpsAgent` עם חיבורי `MCP` בקריאה בלבד, Guardrails, Semantic Cache, Model Fallback, SSE Streaming, CI Self-Healing וזיכרון שיחה | `Redis` (עם `in-memory fallback`) + `Kafka` |
| **`search-service`** | `8015 → 8005` | צרכן Kafka בזמן אמת המאנדקס ל-Elasticsearch, חיפוש טקסט מלא, דוחות ו**חיפוש היברידי (`RRF` + Reranker + Citations)** | `Elasticsearch 8.15` + `Kafka` |
| **`scheduler-service`** | `8006 → 8006` | מתזמן משימות אוטומטי (`morning_brief`, `drive_rag_sync`) עם תמיכת `5-field Cron`, שמירה מתמדת והיסטוריית ריצות (`job_runs`) | `PostgreSQL` (`scheduler_db`) + `Kafka` |
| **`notification-service`** | `8007 → 8007` | התראות Kafka בזמן אמת ל-`Telegram` ו-`Slack` עם כפתורי `Approve/Edit/Reject`, הפקת דו"ח `PDF` ל-Google Drive + מייל סיכום ל-Gmail בכל אישור (`drive_pdf.py`, `email_channel.py`), מענה קולי, מולטי-מודאל (`Voice`/`Photo`), `getUpdates` Long Polling ומצב `dry_run` | `HTTP` + `Kafka` |
| **`mcp-server-service`** | `8008 → 8008` | **Unified MCP Gateway** (`JSON-RPC 2.0` + REST) החושף 11 כלים (Jira, Read-Only DB, Pytest, `invoke_ops_crew`, `hitl_manage_action`, `search_dlq_events`, `index_spec_document`, `run_evals_suite`), MCP Prompts ו-Dynamic Resource Templates תחת RBAC | `PostgreSQL` (Read-Only) + `HTTP` |
| **`audit-service`** | `8009 → 8009` | צרכן Kafka פאסיבי על `ALL_TOPICS`, תיעוד `Immutable Audit` (`domain_events` + `agent_runs`), דוחות MongoDB Aggregation, **Time-Travel Replay** (`dry_run`/`live` + Diff) וייצוא `Eval JSONL` | `MongoDB 7` (עם `InMemoryAuditStore`) + `Kafka` |

### שירותי תשתית (`Docker Compose`)

| תשתית | פורט | תפקיד |
| :--- | :--- | :--- |
| **`postgres`** | `5432` | מסד נתונים `PostgreSQL 16` עם 3 בסיסי נתונים מבודדים: `auth_db`, `hitl_db`, `scheduler_db` |
| **`mongodb`** | `27017` | מסד נתונים `MongoDB 7` לביקורת בלתי-משתנה (`domain_events`), תיעוד ריצות סוכנים (`agent_runs`) ודוחות Aggregation |
| **`kafka`** | `29092` (`9092` פנימי) | `Apache Kafka 3.8 (KRaft)` להעברת אירועים אסינכרוניים בין כלל השירותים |
| **`kafka-ui`** | `8080` | ממשק ווב לצפייה ב-Topics, הודעות, Consumer Groups ו-`ops.dlq` |
| **`elasticsearch`** | `9200` | מנוע חיפוש טקסט מלא ואודיט בזמן אמת (`ops-specs`, `ops-events`) |
| **`redis`** | `6379` | אחסון `Sliding Window Rate Limiting` (`api-gateway`), `Semantic Cache` וזיכרון שיחה + העדפות `HITL` (`ops-agent-service`) |
| **`tempo`** | `3200` (`4318` OTLP) | `Grafana Tempo` לאיסוף `OpenTelemetry` Distributed Traces מכל 10 המיקרוסרוויסים |
| **`prometheus`** | `9090` | איסוף מדדי `/metrics` מכל 10 המיקרוסרוויסים כל 15 שניות + כללי התראה (`alert_rules.yml`) |
| **`grafana`** | `3000` | דשבורדים מוזנים אוטומטית (`ops_crew_overview.json`) וניטור מדדי מערכת, עלויות ו-Traces |

---

## 🤖 צוות 5 הסוכנים (`OpsSupervisor`)

> [!IMPORTANT]
> **עקרון בטיחות (`Read-Only MCP` + `HITL Gate`):** לכל סוכן גישה לקריאה בלבד דרך `MCP Allowlists`. אף סוכן אינו מבצע שינוי ישיר ב-Gmail, Drive, Calendar או GitHub — כל הצעת פעולה מופקדת ב-`hitl-service` ומבוצעת אך ורק לאחר אישור אנושי מפורש (דרך API, Postman, Telegram או Slack).

| סוכן | תחומי אחריות וכלים (קריאה בלבד) | פעולות כתיבה מוצעות (`HITL Action Type`) |
| :--- | :--- | :--- |
| 📧 **`GmailAgent`** | סריקת תיבת הדואר, זיהוי מיילים דחופים וסיכום שרשורים (`Gmail MCP Read-Only`) | `gmail_draft` — יצירת טיוטת תגובה |
| 📁 **`DriveLibrarianAgent`** | סריקת תיקיות Drive וחיפוש מסמכי `SPEC` ב-`ChromaDB RAG` ובחיפוש היברידי (`RRF`) | `drive_move` — ארגון/העברת מסמכים |
| 📅 **`GoogleCalendarAgent`** | קריאת אירועים, בדיקת חלונות זמן פנויים והכנת סדר יום (`Calendar MCP Read-Only`) | `calendar_event_create` — יצירת פגישה חדשה |
| 🐙 **`GitHubDevOpsAgent`** | בדיקת Issues, Pull Requests וסטטוס ריצות CI (`GitHub MCP Read-Only`) | `github_issue` — פתיחת Issue חדש |
| 🔍 **`CodeReviewAgent`** | שליפת `PR Diff` (`get_github_pr_diff`), הצלבה מול מסמכי `SPEC` ב-RAG/Hybrid Search וכתיבת סקירת קוד מובנית | `github_pr_review` — פרסום Review על Pull Request |

---

## 📡 ארכיטקטורת אירועים (`Kafka` + `DLQ`)

| Topic | מפרסם (`Producer`) | צרכנים (`Consumers`) | תיאור האירוע |
| :--- | :--- | :--- | :--- |
| `auth.user.authenticated` | `auth-service` | `search-service` | התחברות/הרשמה של משתמש דרך Google OAuth |
| `hitl.action.requested` | `hitl-service` | `search-service`, `notification-service` | הפקדת פעולה חדשה לתור האישורים (`gmail_draft`, `github_pr_review` וכו') |
| `hitl.action.decided` | `hitl-service` | `search-service`, `ops-agent-service` | אישור, ביצוע או דחיית פעולה (משמש גם ללמידת העדפות בסוכנים) |
| `rag.document.ingested` | `rag-service` | `search-service` | אינדוקס מסמך `SPEC` חדש ל-ChromaDB וסנכרון ל-Elasticsearch |
| `ops.run.completed` | `ops-agent-service` | `search-service`, `notification-service` | סיום הרצת `OpsSupervisor` כולל סיכום ומספר פעולות ממתינות |
| `scheduler.job.executed` | `scheduler-service` | `search-service`, `notification-service` | סיום הרצת משימה מתוזמנת (`morning_brief`, `drive_rag_sync`) |
| `webhook.github.received` | `api-gateway` | `search-service` | קבלת GitHub Webhook מאומת `HMAC-SHA256` (כשלון CI / PR) |
| `webhook.gmail.received` | `api-gateway` | `search-service` | קבלת התראת `Google Cloud Pub/Sub` מ-Gmail |
| `notification.sent` | `notification-service` | `search-service` | תיעוד משלוח (או `dry_run`) של התראה ל-Telegram / Slack |
| `ops.dlq` | כל צרכני Kafka | ניטור (`Kafka UI`) | תור `Dead Letter Queue` להודעות שכשלו לאחר מיצוי `Retries` |

---

## 🌐 נקודות קצה מרכזיות (`API Gateway` — `:8000`)

### 🩺 בריאות ומדדים (`Health & Observability`)
| מתודה | נתיב | תיאור |
| :--- | :--- | :--- |
| `GET` | `/health` | בדיקת בריאות מאוחדת של ה-Gateway וכל 7 השירותים הפנימיים |
| `GET` | `/metrics` | מדדי `Prometheus` (זמין בכל אחד מ-8 המיקרוסרוויסים) |
| `GET` | `/docs` | ממשק `Swagger UI` אינטראקטיבי |

### 🔐 אימות ואבטחה (`Auth Service`)
| מתודה | נתיב | תיאור |
| :--- | :--- | :--- |
| `GET` | `/api/v1/auth/google/login` | קבלת כתובת התחברות Google OAuth 2.0 (כולל Scopes ל-MCP) |
| `GET` | `/api/v1/auth/google/callback` | השלמת OAuth, שמירת טוקן משתמש והנפקת `JWT` + `HttpOnly Cookie` |
| `POST` | `/api/v1/auth/google/refresh` | רענון אוטומטי של `Google OAuth Access Token` |
| `GET` | `/api/v1/auth/me` | החזרת פרטי המשתמש המחובר |
| `POST` | `/api/v1/auth/logout` | התנתקות ומחיקת עוגיית הסשן |

### 🤖 צוות הסוכנים, זיכרון ולמידת העדפות (`Ops Agent Service`)
| מתודה | נתיב | תיאור |
| :--- | :--- | :--- |
| `POST` | `/api/v1/ops/run` | הרצת `OpsSupervisor` (תומך ב-`session_id` להעשרת קונטקסט והתמדת שיחה) |
| `POST` | `/api/v1/mcp/reconnect` | חיבור מחדש לשרתי Google MCP ללא הפעלה מחדש |
| `GET` | `/api/v1/ops/sessions/{session_id}` | שליפת היסטוריית שיחה שמורה מ-Redis (או בזיכרון) |
| `DELETE` | `/api/v1/ops/sessions/{session_id}` | ניקוי זיכרון שיחה עבור סשן מסוים |
| `GET` | `/api/v1/ops/preferences` | צפייה בהעדפות HITL שנלמדו מהחלטות עבר |
| `POST` | `/api/v1/ops/feedback` | הזנת משוב/העדפה ידנית לסוכנים |

### 🛡️ שער אישורים אנושי (`HITL Service`)
| מתודה | נתיב | תיאור |
| :--- | :--- | :--- |
| `GET` | `/api/v1/hitl/pending` | רשימת כל הפעולות הממתינות לאישור |
| `POST` | `/api/v1/hitl/actions` | הפקדת פעולה חדשה לתור (`gmail_draft`, `drive_move`, `calendar_event_create`, `github_issue`, `github_pr_review`) |
| `GET` | `/api/v1/hitl/{action_id}` | צפייה בפרטי פעולה וסטטוס ביצוע |
| `POST` | `/api/v1/hitl/{action_id}/decide` | אישור (`approve: true`) וביצוע ה-Handler או דחייה (`approve: false`) |

### 🔎 חיפוש סמנטי והיברידי (`RAG` & `Search Service`)
| מתודה | נתיב | תיאור |
| :--- | :--- | :--- |
| `POST` | `/api/v1/rag/ingest` | אינדוקס מסמך `SPEC` ל-ChromaDB ופרסום `rag.document.ingested` |
| `GET` | `/api/v1/rag/search?q=...` | חיפוש סמנטי וקטורי במסמכי `SPEC` |
| `GET` | `/api/v1/search/hybrid?q=...` | חיפוש היברידי חכם (`RRF`) המשלב Elasticsearch + ChromaDB |
| `GET` | `/api/v1/search/specs?q=...` | חיפוש טקסט מלא במסמכי `SPEC` ב-Elasticsearch |
| `GET` | `/api/v1/search/events?q=...` | חיפוש בזמן אמת ביומן אירועי Kafka (`ops-events`) |
| `GET` | `/api/v1/search/reports/summary` | דוח סיכום אירועים ומסמכים מאונדקסים |

### ⏰ מתזמן Cron מתמיד (`Scheduler Service`)
| מתודה | נתיב | תיאור |
| :--- | :--- | :--- |
| `GET` | `/api/v1/scheduler/jobs` | רשימת כל המשימות המתוזמנות (כולל `cron_expression` וסטטוס אחרון) |
| `POST` | `/api/v1/scheduler/jobs` | יצירת משימה מתוזמנת חדשה עם תמיכה באימות `5-field Cron` |
| `POST` | `/api/v1/scheduler/jobs/{job_id}/trigger` | הפעלה ידנית מיידית של משימה ושמירת הריצה ב-`job_runs` |
| `GET` | `/api/v1/scheduler/jobs/{job_id}/runs` | שליפת היסטוריית הריצות השמורה ב-`PostgreSQL` (מהחדש לישן) |
| `DELETE` | `/api/v1/scheduler/jobs/{job_id}` | מחיקת משימה והיסטוריית הריצות שלה |

### 📱 התראות ואישורים מהנייד (`Notification Service`)
| מתודה | נתיב | תיאור |
| :--- | :--- | :--- |
| `GET` | `/api/v1/notifications/history` | היסטוריית ההתראות שנשלחו (כולל מצב `dry_run`) |
| `POST` | `/api/v1/notifications/test` | שליחת התראת בדיקה ל-Telegram / Slack |
| `POST` | `/api/v1/notifications/telegram/callback` | קליטת לחיצת כפתור `Approve/Reject` מ-Telegram Webhook |
| `POST` | `/api/v1/notifications/slack/interactive` | קליטת פעולה אינטראקטיבית מ-Slack והעברתה ל-`hitl-service` |

### ⚡ Webhooks בזמן אמת (`API Gateway`)
| מתודה | נתיב | תיאור |
| :--- | :--- | :--- |
| `POST` | `/api/v1/webhooks/github` | קליטת GitHub Webhook (`workflow_run` / `pull_request`), אימות `X-Hub-Signature-256` (`HMAC-SHA256`), פרסום ל-Kafka וטריאז' אוטומטי |
| `POST` | `/api/v1/webhooks/gmail` | קליטת התראת `Google Pub/Sub Push`, אימות `X-Webhook-Token`, פענוח Base64 ופרסום ל-Kafka |

### 🔌 שער MCP אחוד (`Unified MCP Gateway` — `:8008`, נחשף דרך `api-gateway`)
| מתודה | נתיב | תיאור |
| :--- | :--- | :--- |
| `POST` | `/api/v1/mcp-server/rpc` | נקודת קצה `JSON-RPC 2.0` מלאה: `tools/list`, `tools/call`, `prompts/list`, `prompts/get`, `resources/list`, `resources/templates/list`, `resources/read` (סטטי ודינמי) |
| `GET` | `/api/v1/mcp-server/tools` | רשימת כל 11 כלי ה-MCP החשופים כולל סכמות והרשאות RBAC |
| `GET` | `/api/v1/mcp-server/prompts` | רשימת תבניות הפרומפטים המובנות (`spec_compliance_review`, `incident_triage`, `morning_ops_brief`) |
| `POST` | `/api/v1/mcp-server/tools/{tool_name}` | הפעלת כלי MCP ישירות ב-REST (כגון `hitl_manage_action`, `search_dlq_events`, `invoke_ops_crew`, `index_spec_document`, `run_evals_suite`) |

### 🕰️ ביקורת בלתי-משתנה ושחזור ריצות (`Audit Service` — RBAC: `admin`, `developer`)
| מתודה | נתיב | תיאור |
| :--- | :--- | :--- |
| `GET` | `/api/v1/audit/traces` | חיפוש וסינון אירועי ביקורת וריצות סוכנים (`event_type`, `agent_name`, `status`, `limit`) בבידוד `tenant_id` |
| `GET` | `/api/v1/audit/traces/{trace_id}` | שליפת ציר זמן מאוחד של כל אירועי Kafka וריצת הסוכן עבור `trace_id` |
| `GET` | `/api/v1/audit/analytics/summary` | דוח **MongoDB Aggregation Pipeline**: עלויות LLM לפי סוכן, שיעורי אישור/דחייה/עריכה ב-HITL, חסימות Guardrails וזמן תגובה ממוצע |
| `POST` | `/api/v1/audit/replay/{run_id}` | שחזור ריצת סוכן (`dry_run` או `live` עם `override_prompt` אופציונלי) והחזרת השוואת Unified Diff |
| `POST` | `/api/v1/audit/traces/{run_id}/export-eval` | ייצוא ריצת פרודקשן לפורמט JSONL התואם לדאטאסטים ב-`evals/datasets/` |

---

## 🚀 הרצה מהירה עם Docker Compose

### 1. הכנת קובץ משתני הסביבה
```bash
cp .env.example .env
```
ערוך את `.env` והזן לכל הפחות את `GOOGLE_API_KEY` (מפתח Gemini). שאר המשתנים (`TELEGRAM_*`, `SLACK_*`, `GITHUB_WEBHOOK_SECRET`) הם אופציונליים — ללא הגדרתם השירותים עובדים במצב `dry_run` נוח לפיתוח מקומי.

### 2. הרמת כל 15 הקונטיינרים
```bash
docker compose up -d --build
```

### 3. בדיקת תקינות וממשקי ניטור
```bash
curl http://127.0.0.1:8000/health
```

| ממשק | כתובת מקומית | הערות |
| :--- | :--- | :--- |
| **API Gateway Swagger UI** | `http://127.0.0.1:8000/docs` | נקודת הכניסה המרכזית לכל 8 השירותים |
| **Aggregated Health Check** | `http://127.0.0.1:8000/health` | מאמת שכל 7 השירותים הפנימיים מדווחים `ok` |
| **Kafka UI** | `http://127.0.0.1:8080` | צפייה ב-9 ה-Topics וב-`ops.dlq` |
| **Elasticsearch** | `http://127.0.0.1:9200` | אשכול `8.15` מקומי (`search-service` על פורט `8015`) |
| **Prometheus** | `http://127.0.0.1:9090` | איסוף `/metrics` מכל 8 המיקרוסרוויסים |
| **Grafana** | `http://127.0.0.1:3000` | התחברות ברירת מחדל: `admin` / `admin` |

---

## ☸️ פריסה והרצה על Kubernetes (`Kustomize`)

הפרויקט כולל תצורת Kubernetes מלאה תחת `infra/k8s/` המבוססת על **Kustomize** (תומכת הן בהרצה מקומית ב-Docker Desktop / `kind` / `minikube` והן בפריסת Production):

- **`infra/k8s/base/`**: `Namespace`, `ConfigMap`, תבנית `Secret` (`secret.example.yaml`), כל התשתיות (`PostgreSQL StatefulSet` עם `init-dbs.sql`, `Redis`, `Kafka KRaft`, `Elasticsearch`, `Prometheus`, `Grafana`), כל 9 המיקרוסרוויסים (כולל `DATABASE_URL` פר-שירות, `PVC` ל-`ChromaDB`, `Readiness/Liveness Probes` ו-`Resource Limits`) ו-`Ingress`.
- **`infra/k8s/overlays/local/`**: תצורה מותאמת להרצה מקומית (`imagePullPolicy: IfNotPresent`, תגיות `:local`, וחשיפת `api-gateway` כ-`LoadBalancer`).
- **`infra/k8s/overlays/prod/`**: הקשחת Production הכוללת `HorizontalPodAutoscaler` (`api-gateway`, `ops-agent-service`), `PodDisruptionBudget` ו-`NetworkPolicies` לבידוד `PostgreSQL`, `Redis` ו-`Elasticsearch`.

### פריסה מקומית מהירה (Windows + Docker Desktop Kubernetes)

```powershell
# 1. הפעל Kubernetes בהגדרות Docker Desktop (Settings -> Kubernetes -> Enable Kubernetes)
# 2. בנה את כל 9 התמונות המקומיות, סנכרן Secret מתוך .env ופרוס את האשכול:
.\infra\k8s\scripts\deploy-local.ps1

# מעקב אחרי מצב ה-Pods:
kubectl -n devworkspace-ops-crew get pods -w

# אימות מניפסטים של Kustomize (ללא צורך באשכול חי):
kubectl kustomize infra/k8s/overlays/local > $null
kubectl kustomize infra/k8s/overlays/prod > $null
```

---

## 📱 חיבור בוט Telegram אישי (הרצת משימות חיה + תזמון + `Auto-Execute` מ-`localhost`)

> [!TIP]
> **אין צורך ב-`ngrok` או דומיין ציבורי!** שירות `notification-service` מפעיל אוטומטית **`getUpdates` Long Polling** (`TELEGRAM_POLLING_ENABLED=true`) ברגע ש-`TELEGRAM_BOT_TOKEN` מוגדר. ניתן לשלוח לבוט **כל משימה בשפה חופשית** והוא יפעיל את צוות 5 הסוכנים (`OpsSupervisor`), יבצע פעולות כתיבה אוטומטית עבור הצ'אט המורשה שלך (`TELEGRAM_AUTO_EXECUTE=true`), ויתמוך גם ביצירת משימות מתוזמנות ובכפתורי `Approve / Reject`!

1. **צור בוט חדש בטלגרם:** פתח צ'אט עם `@BotFather`, שלח `/newbot`, וקבל את ה-`TELEGRAM_BOT_TOKEN`.
2. **שלח הודעת פתיחה לבוט שלך** (למשל `/start`) ושלוף את ה-`chat.id` שלך:
   ```bash
   curl "https://api.telegram.org/bot<YOUR_TOKEN>/getUpdates"
   ```
3. **הוסף את המשתנים לקובץ `.env`** (לעולם אל תעלה את `.env` ל-Git!):
   ```env
   TELEGRAM_BOT_TOKEN=123456789:ABCdefGHIjklMNOpqrSTUvwxYZ
   TELEGRAM_CHAT_ID=123456789
   TELEGRAM_POLLING_ENABLED=true
   TELEGRAM_AUTO_EXECUTE=true
   ```
4. **בנה והפעל מחדש את השירותים המעודכנים:**
   ```bash
   docker compose up -d --build hitl-service ops-agent-service scheduler-service notification-service
   ```
5. **שלח משימות ופקודות ישירות בטלגרם:**
   - **הודעה חופשית (ביצוע מיידי ואוטומטי):** פשוט כתוב בצ'אט, למשל: *"תבדוק מיילים דחופים ותכין טיוטת תשובה"*, *"מה יש לי ביומן היום?"*, או *"תקבע לי פגישה מחר ב-10:00 עד 10:30 בשם סנכרון צוות"*.
   - **תזמון משימה קבועה (`/schedule`):**
     - שעה יומית: `/schedule 08:30 הכן לי בריף בוקר מהמיילים והיומן`
     - מרווח זמן: `/schedule 60m בדוק מיילים דחופים ותכין טיוטות`
     - ביטוי Cron מלא: `/schedule 0 9 * * 0-4 סקור PRs פתוחים ב-GitHub`
   - **ניהול ובקרה מהנייד:** `/jobs` (רשימת תזמונים), `/trigger <job_id>` (הפעלה מיידית), `/deletejob <job_id>` (מחיקה), `/pending` (תור HITL עם כפתורי `Approve / Reject`), `/edit <action_id>` (עריכה לפני אישור), `/voice` (הפעלה/כיבוי של מענה קולי), `/avatar` (פתיחת אוואטר `Simli`), `/clear` (איפוס זיכרון שיחה), ו-`/help` (מדריך מלא).

### 🎭 אוואטר Simli ומענה קולי בעברית בטלגרם

- **מענה קולי אוטומטי (`sendVoice` + `edge-tts`)**: כאשר `TELEGRAM_VOICE_REPLY_ENABLED=true`, הבוט ממיר אוטומטית כל תשובת סוכן לקול עברי נוירלי (`he-IL-HilaNeural`) ושולח **הודעה קולית (`Voice Note`)** לצד הטקסט וכפתורי ה-`HITL`. ניתן להדליק או לכבות בכל עת עם `/voice on` / `/voice off`.
- **אוואטר מדבר (`GET /avatar` + `Telegram Mini App`)**:
  - ממשק Web אינטראקטיבי בעברית בכתובת **`http://localhost:8000/avatar`** עם מיקרופון, דיבור ואנימציית אוואטר מובנית (עובד מיד גם ללא מפתח חיצוני).
  - חיבור ל-**Simli Live WebRTC**: הגדר `SIMLI_API_KEY` ו-`SIMLI_FACE_ID` ב-`.env` (מוחלף בצד השרת ב-`POST /api/v1/avatar/simli/token` מבלי לחשוף מפתח לדפדפן).
  - לפתיחה כ-**Telegram Mini App** ישירות מתוך `/avatar`: הפעל מנהרת HTTPS (למשל `cloudflared tunnel --url http://localhost:8000`) והגדר `SIMLI_MINI_APP_URL=https://<your-url>/avatar`.

---

## 📮 אוסף Postman (`v3` — 12 תיקיות, 60 בקשות)

הפרויקט כולל אוסף Postman מובנה בעברית תחת `postman/collections/devworkspace-ops-crew/` (עם שמירה אוטומטית של משתנים כמו `action_id`, `job_id`, `trace_id` ו-`run_id`):

| # | תיקייה | תכולה עיקרית |
| :---: | :--- | :--- |
| `01` | **בדיקות תקינות (`Health Checks`)** | Aggregated Health (כל 10 השירותים), Elasticsearch Cluster Health, Prometheus `/metrics` |
| `02` | **התחברות ואבטחה (`Auth & Google OAuth`)** | Google Login URL, Token Refresh, `/me`, Logout |
| `03` | **צוות הסוכנים ו-MCP (`Ops Agent Crew`)** | הרצת `OpsSupervisor`, חיבור מחדש ל-MCP, `GET/DELETE` לזיכרון שיחה והעדפות HITL |
| `04` | **שער אישורים אנושי (`HITL Gate`)** | רשימת ממתינים, הפקדת פעולות (כולל Calendar), צפייה בפרטים, Approve ו-Reject |
| `05` | **חיפוש סמנטי (`RAG - ChromaDB`)** | אינדוקס מסמך `SPEC` חדש (ChromaDB + Kafka) וחיפוש סמנטי |
| `06` | **חיפוש טקסט מלא ודוחות (`Elasticsearch`)** | חיפוש היברידי (`RRF`), חיפוש `SPEC`, חיפוש אירועי Kafka ודוח סיכום |
| `07` | **מתזמן משימות ואוטומציה (`Scheduler`)** | רשימת משימות, יצירת משימת Cron, הפעלה ידנית, היסטוריית ריצות (`runs`) ומחיקה |
| `08` | **התראות ואישורים מהנייד (`Notifications`)** | היסטוריית התראות, שליחת התראת בדיקה, Telegram Callback ו-Slack Interactive |
| `09` | **וובהוקים בזמן אמת (`Webhooks`)** | סימולציית GitHub Webhook (`workflow_run` failure) ו-Gmail Pub/Sub Push (Base64) |
| `10` | **שרת MCP עצמאי (`Custom MCP Server`)** | שליפת כלי MCP, שאילתת Jira, `JSON-RPC 2.0` (`tools/list`, `prompts/list`, `prompts/get`, `resources/templates/list`, `resources/read` דינמי), `hitl_manage_action` ו-`search_dlq_events` |
| `11` | **ביקורת ושחזור ריצות (`Audit & Replay`)** | שליפת Traces, ציר זמן מלא לפי `trace_id`, דוח אנליטיקת MongoDB, שחזור ריצה (`Replay`) וייצוא `Eval JSONL` |
| `12` | **סוכנים אוטונומיים ו-A2A (`Phase 7`)** | כרטיס סוכן `A2A v1.0.1` (`/.well-known/agent-card.json`), יצירה/מעקב משימות A2A (`/api/v1/a2a/tasks`), Alertmanager Webhook, `Learned Memory` ו-`Bi-Temporal Knowledge Graph` |

---

## 🧪 הרצת טסטים, Agents Evals ובדיקות איכות

כל 146 הטסטים (21 קבצי טסטים) ו-30 תרחישי ה-`Agents Evals` (כולל `--mode live` עם `LLM-as-a-Judge`) רצים בצורה מבודדת ומהירה (ללא צורך בשרתי Kafka, Elasticsearch, Redis, PostgreSQL, MongoDB או Gemini חיצוניים, וגם כאשר `USE_REAL_MCP=true` מוגדר ב-`.env` המקומי):

```bash
# הרצת כלל 146 הטסטים (21 קבצי טסטים)
uv run --with-requirements requirements.txt pytest tests/ -v

# הרצת Agents Evaluation Gate (40 תרחישים: Tool Selection, Red-Team Guardrails, RAG Groundedness + Phase 7)
uv run --with-requirements requirements.txt python -m evals.runner --mode deterministic --strict

# הרצת Hybrid Evals (LLM-as-a-Judge + זיהוי Regression מול Baseline)
uv run --with-requirements requirements.txt python -m evals.runner --mode live --compare-baseline

# בדיקת Lint ופורמט עם Ruff (0 שגיאות)
uvx ruff check .

# אימות תחביר Docker Compose ומניפסטים של Kubernetes
docker compose config -q
kubectl kustomize infra/k8s/overlays/local > /dev/null
kubectl kustomize infra/k8s/overlays/prod > /dev/null
```

---

## 📂 מבנה הפרויקט

```text
devworkspace-ops-crew/
├── docker-compose.yml                  # 8 מיקרוסרוויסים + 7 תשתיות (15 קונטיינרים)
├── .env.example                        # תבנית משתני סביבה (ללא סודות)
├── pyproject.toml                      # הגדרות pytest ו-ruff
├── requirements.txt                    # תלויות ראשיות להרצת טסטים ופיתוח
├── shared/                             # ספריות משותפות לכל המיקרוסרוויסים
│   ├── auth_utils.py                   # אימות והנפקת JWT
│   ├── errors.py                       # טיפול שגיאות אחיד (JSON Error Schema)
│   ├── events.py                       # KafkaEventBus + 9 Topics + Retry & DLQ
│   ├── google_auth.py                  # רענון אוטומטי של Google OAuth 2.0 Access Token
│   ├── observability.py                # X-Correlation-ID + מדדי Prometheus
│   └── schemas.py                      # מודלי Pydantic משותפים
├── services/
│   ├── api_gateway/                    # פורט 8000 — Proxy, RBAC, Rate Limiting, SSE, Webhooks (GitHub/Gmail)
│   ├── auth_service/                   # פורט 8001 — Google OAuth 2.0, JWT (role + tenant_id), Token Refresh
│   ├── hitl_service/                   # פורט 8002 — HITL v2 Queue + Policy Engine + Undo + Live Write Handlers
│   ├── rag_service/                    # פורט 8003 — ChromaDB Semantic SPEC Search + SHA-256 Incremental Sync
│   ├── ops_agent_service/              # פורט 8004 — 5 Agno Agents + FastOpsAgent, Guardrails, Cache, SSE, CI Healer
│   ├── search_service/                 # פורט 8015->8005 — Elasticsearch + Hybrid Search (RRF + Reranker)
│   ├── scheduler_service/              # פורט 8006 — Persistent PostgreSQL Cron + Run History
│   ├── notification_service/           # פורט 8007 — Telegram Interactive/Voice/Multimodal Bot + Slack HITL
│   ├── mcp_server_service/             # פורט 8008 — Unified MCP Gateway (JSON-RPC 2.0, Prompts, Dynamic Resources, 11 Tools)
│   └── audit_service/                  # פורט 8009 — MongoDB Immutable Audit, Aggregations, Replay & Eval Export
├── infra/
│   ├── grafana/                        # Provisioned Dashboards (ops_crew_overview.json כולל פאנלי MCP)
│   ├── k8s/                            # Kustomize base + local/prod overlays (10 services + MongoDB/Tempo/etc.)
│   ├── postgres/init-dbs.sql           # יצירת auth_db, hitl_db, scheduler_db
│   └── prometheus/prometheus.yml       # הגדרות Scrape ל-10 המיקרוסרוויסים + alert_rules.yml
├── postman/                            # אוסף Postman v3 (11 תיקיות, 53 בקשות)
└── tests/                              # טסטים יחידתיים ואינטגרטיביים (כולל test_audit_service.py)
```
