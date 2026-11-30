<div align="center">

# 🚀 DevWorkspace Ops Crew

### מערכת Multi-Agent מבוזרת (`9` מיקרוסרוויסים + `Custom MCP Server`) עם `Guardrails`, `Context Engineering`, `Agents Evals`, `Kubernetes`, `OpenTelemetry` ובוט `Telegram` חי

[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-9%20Microservices-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Agno Multi-Agent](https://img.shields.io/badge/Agno-5%20AI%20Agents%20%2B%20MCP-6366F1?style=for-the-badge&logo=openai&logoColor=white)](https://github.com/agno-agi/agno)
[![Apache Kafka](https://img.shields.io/badge/Apache%20Kafka-KRaft%20%2B%20DLQ-231F20?style=for-the-badge&logo=apachekafka&logoColor=white)](https://kafka.apache.org/)
[![Elasticsearch + ChromaDB](https://img.shields.io/badge/Hybrid%20Search-ES%208.15%20%2B%20ChromaDB%20RRF-005571?style=for-the-badge&logo=elasticsearch&logoColor=white)](https://www.elastic.co/)
[![PostgreSQL 16](https://img.shields.io/badge/PostgreSQL-16%20(3%20DBs)-4169E1?style=for-the-badge&logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![Redis 7](https://img.shields.io/badge/Redis-7%20(Cache%20%2B%20Memory)-DC382D?style=for-the-badge&logo=redis&logoColor=white)](https://redis.io/)
[![Observability](https://img.shields.io/badge/Observability-Prometheus%20%2B%20Grafana%20%2B%20Tempo-E6522C?style=for-the-badge&logo=prometheus&logoColor=white)](https://prometheus.io/)
[![Kubernetes & Docker](https://img.shields.io/badge/K8s%20%2B%20Docker-17%20Containers-2496ED?style=for-the-badge&logo=kubernetes&logoColor=white)](https://kubernetes.io/)
[![Tests](https://img.shields.io/badge/Tests-132%20Passed-22C55E?style=for-the-badge&logo=pytest&logoColor=white)](#-הרצת-טסטים-agents-evals-ובדיקות-איכות)
[![Evals Gate](https://img.shields.io/badge/Agents%20Evals-30%20Scenarios%20%2B%20LLM--Judge-8B5CF6?style=for-the-badge)](#-הרצת-טסטים-agents-evals-ובדיקות-איכות)
[![Ruff](https://img.shields.io/badge/Lint-Ruff%20Clean-D7FF64?style=for-the-badge&logo=ruff&logoColor=black)](#-הרצת-טסטים-agents-evals-ובדיקות-איכות)

[יכולות מרכזיות](#-יכולות-מרכזיות) • [ארכיטקטורה](#-ארכיטקטורת-המערכת) • [קטלוג שירותים](#-קטלוג-מיקרוסרוויסים-ותשתיות) • [צוות הסוכנים](#-צוות-5-הסוכנים-opssupervisor) • [אירועי Kafka](#-ארכיטקטורת-אירועים-kafka--dlq) • [מדריך API](#-נקודות-קצה-מרכזיות-api-gateway--8000) • [Docker & K8s](#-הרצה-מהירה-עם-docker-compose) • [בוט Telegram](#-חיבור-בוט-telegram-אישי-משימות-אישורי-hitl-ותזמון-מ-localhost) • [טסטים ו-Evals](#-הרצת-טסטים-agents-evals-ובדיקות-איכות)

</div>

---

## ✨ יכולות מרכזיות

מערכת **`DevWorkspace Ops Crew`** מאחדת אוטומציה יומיומית של **Gmail**, **Google Drive**, **Google Calendar**, **GitHub** ו-**Jira** מעל ארכיטקטורת **`9` מיקרוסרוויסים** מונחית-אירועים (`Event-Driven`), עם אבטחת `Read-Only MCP`, שער אישורים אנושי מתקדם (`HITL v2`), ניטור `OpenTelemetry` מלא ובוט `Telegram` חי הכולל כפתורי אישור אינטראקטיביים, תמיכה בשפה טבעית, קול ותמונות.

| יכולת | תיאור |
| :--- | :--- |
| 🤖 **מצב היברידי: `5` סוכנים + `FastOpsAgent`** | תזמור אוטונומי דרך `OpsSupervisor` (`GmailAgent`, `DriveLibrarianAgent`, `GoogleCalendarAgent`, `GitHubDevOpsAgent`, `CodeReviewAgent`) ל-API, לצד **`FastOpsAgent`** אחוד ומהיר לטלגרם (`OPS_FAST_SINGLE_AGENT_FOR_TELEGRAM=true`) החוסך ~70% בצריכת `RPM`. |
| 🛡️ **שער אישורים `HITL v2` + Policy Engine** | כל פעולת כתיבה (`gmail_draft`, `gmail_send`, `drive_move`, `calendar_event_create`, `github_issue`, `github_pr_review`) עוברת דרך `hitl-service` עם סיווג סיכון (`LOW` / `MEDIUM` / `HIGH` ב-`policies.yaml`), חסימת `auto_approve` לפעולות `HIGH`, עריכת `PATCH` לפני אישור, `Idempotency-Key`, תפוגת `TTL`, ביטול מפצה (`Undo`), ובידוד `Tenant`. |
| 📱 **בוט `Telegram` חכם (HITL, שפה טבעית, קול ותמונות)** | `notification-service` פועל עם `getUpdates` Long Polling (ללא `ngrok`) ומציג כרטיסי אישור עם כפתורי `Approve` / `Edit` / `Reject`, תומך באישור/דחייה בשפה טבעית (`תאשר`, `תאשר ושלח`, `תאשר הכל`, `דחה`, `בטל`), `Reply-to-Edit`, פקודות `/approve`, `/reject`, `/pending`, `/schedule`, הודעות קוליות (`Voice-to-Ops`) וצילומי מסך (`Screenshot-to-Issue`). |
| ⚡ **SSE Streaming, Semantic Cache & Model Fallback** | הזרמת תשובות בזמן אמת (`POST /api/v1/ops/run/stream` + `TelegramLiveProgress`), קאש סמנטי ב-`Redis`, ומעבר אוטומטי בין מודלי Gemini (`ModelRouter`) במקרה של `429` או Timeout. |
| 🔒 **Guardrails, Context Engineering & Multi-Tenant RBAC** | סינון `Prompt Injection` ומיסוך `PII`/סודות לפני ואחרי ה-LLM (`guardrails.py`), ניהול קונטקסט דטרמיניסטי (`context_manager.py`), והרשאות תפקיד (`admin` / `developer` / `viewer`) + `tenant_id` ב-`JWT` (`shared/rbac.py`). |
| 🔌 **Custom MCP Server (`:8008`)** | שרת `JSON-RPC 2.0` עצמאי (`mcp-server-service`) החושף כלים ל-Jira, שאילתות `PostgreSQL` לקריאה בלבד (`SELECT` + `LIMIT` כפוי) והרצת `Pytest` ללקוחות חיצוניים (`Cursor`, `Claude Code`). |
| 🔎 **RAG v2 + חיפוש היברידי (`RRF` + Reranker)** | סנכרון אינקרמנטלי מבוסס `SHA-256` (`sync_tracker.py`), שילוב `Elasticsearch 8.15` + `ChromaDB` ב-`Reciprocal Rank Fusion`, ו-Post-RRF Reranking עם ציטוטים (`reranker.py`). |
| 🩺 **CI Self-Healing + Webhooks בזמן אמת** | קליטת `GitHub Webhooks` מאומתי `HMAC-SHA256` ו-`Gmail Pub/Sub`, אבחון אוטומטי של כשלי CI (`ci_healer.py`) ופרסום הצעת תיקון (`ci.diagnosis.ready`) ישירות לטלגרם עם כפתור `Edit`. |
| ⏰ **מתזמן Cron מתמיד (`PostgreSQL`)** | `scheduler-service` שומר משימות (`scheduled_jobs`) והיסטוריית ריצות (`job_runs`) ב-`scheduler_db`, עם תמיכת `5-field Cron` (כגון `0 8 * * 0-4` לבריף בוקר א׳–ה׳). |
| 📊 **Observability מלא (`Prometheus`, `Grafana`, `Tempo`)** | `X-Correlation-ID` + `W3C traceparent` (`shared/tracing.py`) בכל `9` המיקרוסרוויסים אל `Grafana Tempo`, מדדי `/metrics` + `alert_rules.yml`, דשבורדים אוטומטיים ב-`Grafana`, `Kafka UI` ו-`Dead Letter Queue` (`ops.dlq`). |

---

## 🏗️ ארכיטקטורת המערכת

```mermaid
flowchart TB
    subgraph Clients["Clients & External Triggers"]
        USER["Browser / Swagger UI / Postman"]
        MOBILE["Telegram Bot (HITL / Voice / Photo) & Slack"]
        MCPCLIENT["External MCP Clients (Cursor / Claude Code)"]
        HOOKS["GitHub HMAC & Gmail Pub/Sub Webhooks"]
    end

    subgraph Edge["Unified Edge Layer"]
        GW["api-gateway :8000<br/>JWT + RBAC • Redis Rate Limit • SSE Proxy • Webhooks"]
    end

    subgraph Services["8 Backend Microservices"]
        AUTH["auth-service :8001<br/>Google OAuth 2.0 • JWT (role/tenant) • Token Refresh"]
        HITL["hitl-service :8002<br/>HITL v2 Policy Engine • PATCH/Undo/TTL • Live Handlers"]
        RAG["rag-service :8003<br/>RAG v2 (SHA-256 Sync • ChromaDB • Reranker)"]
        OPS["ops-agent-service :8004<br/>5 Agents + FastOpsAgent • SSE • Cache • Router • CI Healer"]
        SEARCH["search-service :8015 -> :8005<br/>Hybrid RRF • Full-Text • Audit Reports"]
        SCHED["scheduler-service :8006<br/>Persistent Cron • Job Run History • Tenant Isolation"]
        NOTIF["notification-service :8007<br/>Telegram HITL/NL/Multimodal Bot • Slack"]
        MCPSRV["mcp-server-service :8008<br/>Custom MCP Server (JSON-RPC 2.0 • RBAC • Read-Only DB)"]
    end

    subgraph Data["Data, Messaging & Observability"]
        PG[("PostgreSQL 16 :5432<br/>auth_db • hitl_db • scheduler_db")]
        KAFKA{{"Apache Kafka KRaft :9092/:29092<br/>12 Topics + ops.dlq • Kafka UI :8080"}}
        CHROMA[("ChromaDB<br/>Vector Store")]
        ES[("Elasticsearch 8.15 :9200<br/>ops-specs • ops-events")]
        REDIS[("Redis 7 :6379<br/>Rate Limit • Session Memory • Semantic Cache")]
        PROM["Prometheus :9090<br/>Scrapes 9 Services /metrics + Alerts"]
        TEMPO["Grafana Tempo :3200/:4318<br/>OpenTelemetry Distributed Traces"]
        GRAF["Grafana :3000<br/>Provisioned Dashboards & Tempo"]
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
    NOTIF --> OPS
    NOTIF --> SCHED

    PROM --> GRAF
    TEMPO --> GRAF
```

---

## 🧩 קטלוג מיקרוסרוויסים ותשתיות

### `9` המיקרוסרוויסים

| שירות | פורט (`Host → Container`) | תפקיד עיקרי | אחסון ותשתית |
| :--- | :--- | :--- | :--- |
| **`api-gateway`** | `8000 → 8000` | נקודת כניסה אחידה, אימות `JWT` + `RBAC` + `HttpOnly Cookie`, `Sliding Window Rate Limiting`, `SSE Proxy`, `X-Correlation-ID`, קליטת Webhooks (`GitHub`/`Gmail`) וניתוב לכל השירותים | `Redis` + `Kafka` |
| **`auth-service`** | `8001 → 8001` | `Google OAuth 2.0` (`Gmail`, `Drive`, `Calendar`), הנפקת `JWT` (כולל `role` ו-`tenant_id`), רענון טוקנים (`/google/refresh`) ושמירת טוקני `MCP` מבודדים לכל משתמש | `PostgreSQL` (`auth_db`) + `Kafka` |
| **`hitl-service`** | `8002 → 8002` | שער אישורים `HITL v2`: Policy Engine (`LOW`/`MEDIUM`/`HIGH`), עריכת `PATCH`, `Idempotency-Key`, תפוגת `TTL`, `Undo`, והרצת `Write Handlers` חיים | `PostgreSQL` (`hitl_db`) + `Kafka` |
| **`rag-service`** | `8003 → 8003` | סנכרון אינקרמנטלי (`SHA-256`), חלוקת מסמכי `SPEC` למקטעים (`Chunking`), אינדוקס וקטורי וחיפוש סמנטי עם Reranking וציטוטים | `ChromaDB` + `Kafka` |
| **`ops-agent-service`** | `8004 → 8004` | צוות `5` סוכני `Agno` + `FastOpsAgent`, `Guardrails`, `ContextManager`, `SSE Streaming`, `Semantic Cache`, `ModelRouter`, `CI Self-Healing` ולמידת העדפות `HITL` | `Redis` + `Kafka` |
| **`search-service`** | `8015 → 8005` | צרכן Kafka בזמן אמת המאנדקס ל-Elasticsearch, חיפוש טקסט מלא, דוחות ו**חיפוש היברידי (`RRF`)** המשלב `Elasticsearch` + `ChromaDB` | `Elasticsearch 8.15` + `Kafka` |
| **`scheduler-service`** | `8006 → 8006` | מתזמן משימות אוטומטי (`morning_brief`, `drive_rag_sync`) עם תמיכת `5-field Cron`, בידוד `Tenant`, שמירה מתמדת והיסטוריית ריצות (`job_runs`) | `PostgreSQL` (`scheduler_db`) + `Kafka` |
| **`notification-service`** | `8007 → 8007` | התראות Kafka בזמן אמת ל-`Telegram` ו-`Slack`, בוט משימות/תזמון אינטראקטיבי, אישורי `HITL` בכפתורים ובשפה טבעית, `Reply-to-Edit` ומולטימודל (קול ותמונות) | `HTTP` + `Kafka` |
| **`mcp-server-service`** | `8008 → 8008` | שרת `Custom MCP` (`JSON-RPC 2.0`) עם אכיפת `RBAC`, חיבור Jira, שאילתות `PostgreSQL` לקריאה בלבד (`SELECT` + `LIMIT`) והרצת בדיקות | `PostgreSQL` (Read-Only) |

### `8` שירותי התשתית (`Docker Compose` / `Kubernetes`)

| תשתית | פורט | תפקיד |
| :--- | :--- | :--- |
| **`postgres`** | `5432` | מסד נתונים `PostgreSQL 16` עם `3` בסיסי נתונים מבודדים: `auth_db`, `hitl_db`, `scheduler_db` |
| **`kafka`** | `29092` (`9092` פנימי) | `Apache Kafka 3.8 (KRaft)` להעברת אירועים אסינכרוניים בין כלל השירותים |
| **`kafka-ui`** | `8080` | ממשק ווב לצפייה ב-Topics, הודעות, Consumer Groups ו-`ops.dlq` |
| **`elasticsearch`** | `9200` | מנוע חיפוש טקסט מלא ואודיט בזמן אמת (`ops-specs`, `ops-events`) |
| **`redis`** | `6379` | אחסון `Rate Limiting` (`api-gateway`), זיכרון שיחה, העדפות `HITL` ו-`Semantic Cache` (`ops-agent-service`) |
| **`prometheus`** | `9090` | איסוף מדדי `/metrics` מכל `9` המיקרוסרוויסים + כללי התראה (`alert_rules.yml`) |
| **`tempo`** | `3200` / `4318` | `Grafana Tempo` לאיסוף ואחסון Distributed Traces (`OpenTelemetry OTLP`) |
| **`grafana`** | `3000` | דשבורדים מוזנים אוטומטית (`infra/grafana/provisioning/`) כולל מדדי Prometheus ו-Tempo |

---

## 🤖 צוות 5 הסוכנים (`OpsSupervisor`)

> [!IMPORTANT]
> **עקרון בטיחות (`Read-Only MCP` + `HITL Gate`):** לכל סוכן גישה לקריאה בלבד דרך `MCP Allowlists`. אף סוכן אינו מבצע שינוי ישיר ב-Gmail, Drive, Calendar או GitHub — כל הצעת פעולה מופקדת ב-`hitl-service` ומבוצעת בהתאם למדיניות הסיכון (`policies.yaml`) ולאישור אנושי מפורש.

| סוכן | תחומי אחריות וכלים (קריאה בלבד) | פעולות כתיבה מוצעות (`HITL Action Type`) | רמת סיכון ברירת מחדל |
| :--- | :--- | :--- | :---: |
| 📧 **`GmailAgent`** | סריקת תיבת הדואר, זיהוי מיילים דחופים וסיכום שרשורים (`Gmail API / MCP`) | `gmail_draft` (טיוטה), `gmail_send` (שליחה חיה) | `LOW` / `HIGH` |
| 📁 **`DriveLibrarianAgent`** | סריקת תיקיות Drive וחיפוש מסמכי `SPEC` ב-`ChromaDB RAG` ובחיפוש היברידי (`RRF`) | `drive_move` — ארגון/העברת מסמכים | `MEDIUM` |
| 📅 **`GoogleCalendarAgent`** | קריאת אירועים, בדיקת חלונות זמן פנויים והכנת סדר יום (`Calendar API / MCP`) | `calendar_event_create` — יצירת פגישה חדשה | `MEDIUM` |
| 🐙 **`GitHubDevOpsAgent`** | בדיקת Issues, Pull Requests וסטטוס ריצות CI (`GitHub API / MCP`) | `github_issue` — פתיחת Issue חדש | `MEDIUM` |
| 🔍 **`CodeReviewAgent`** | שליפת `PR Diff` (`get_github_pr_diff`), הצלבה מול מסמכי `SPEC` וכתיבת סקירת קוד | `github_pr_review` — פרסום Review על PR | `HIGH` |

---

## 📡 ארכיטקטורת אירועים (`Kafka` + `DLQ`)

| Topic | מפרסם (`Producer`) | צרכנים (`Consumers`) | תיאור האירוע |
| :--- | :--- | :--- | :--- |
| `auth.user.authenticated` | `auth-service` | `search-service` | התחברות/הרשמה של משתמש דרך Google OAuth |
| `hitl.action.requested` | `hitl-service` | `search-service`, `notification-service` | הפקדת פעולה חדשה לתור האישורים |
| `hitl.action.decided` | `hitl-service` | `search-service`, `ops-agent-service` | אישור, ביצוע או דחיית פעולה (משמש גם ללמידת העדפות) |
| `hitl.action.expired` | `hitl-service` | `search-service` | תפוגת פעולה שלא אושרה בתוך חלון ה-`TTL` |
| `hitl.action.undone` | `hitl-service` | `search-service` | הפעלת ביטול מפצה (`Compensating Rollback`) לפעולה שבוצעה |
| `rag.document.ingested` | `rag-service` | `search-service` | אינדוקס מסמך `SPEC` חדש ל-ChromaDB וסנכרון ל-Elasticsearch |
| `ops.run.completed` | `ops-agent-service` | `search-service`, `notification-service` | סיום הרצת סוכנים כולל טלמטריה ומספר פעולות ממתינות |
| `ci.diagnosis.ready` | `ops-agent-service` | `notification-service` | השלמת אבחון כשל CI (`CI Self-Healing`) והצעת תיקון |
| `scheduler.job.executed` | `scheduler-service` | `search-service`, `notification-service` | סיום הרצת משימה מתוזמנת (`morning_brief`, `drive_rag_sync`) |
| `webhook.github.received` | `api-gateway` | `search-service` | קבלת GitHub Webhook מאומת `HMAC-SHA256` |
| `webhook.gmail.received` | `api-gateway` | `search-service` | קבלת התראת `Google Cloud Pub/Sub` מ-Gmail |
| `notification.sent` | `notification-service` | `search-service` | תיעוד משלוח (או `dry_run`) של התראה ל-Telegram / Slack |
| `ops.dlq` | כל צרכני Kafka | ניטור (`Kafka UI`) | תור `Dead Letter Queue` להודעות שכשלו לאחר מיצוי `Retries` |

---

## 🌐 נקודות קצה מרכזיות (`API Gateway` — `:8000`)

### 🩺 בריאות ומדדים (`Health & Observability`)
| מתודה | נתיב | תיאור |
| :--- | :--- | :--- |
| `GET` | `/health` | בדיקת בריאות מאוחדת של ה-Gateway וכל `8` השירותים הפנימיים |
| `GET` | `/metrics` | מדדי `Prometheus` (זמין בכל אחד מ-`9` המיקרוסרוויסים) |
| `GET` | `/docs` | ממשק `Swagger UI` אינטראקטיבי |

### 🔐 אימות ואבטחה (`Auth Service`)
| מתודה | נתיב | תיאור |
| :--- | :--- | :--- |
| `GET` | `/api/v1/auth/google/login` | קבלת כתובת התחברות Google OAuth 2.0 (כולל Scopes ל-MCP) |
| `GET` | `/api/v1/auth/google/callback` | השלמת OAuth, שמירת טוקן משתמש והנפקת `JWT` (`role`/`tenant_id`) + `HttpOnly Cookie` |
| `POST` | `/api/v1/auth/google/refresh` | רענון אוטומטי של `Google OAuth Access Token` |
| `GET` | `/api/v1/auth/me` | החזרת פרטי המשתמש המחובר |
| `POST` | `/api/v1/auth/logout` | התנתקות ומחיקת עוגיית הסשן |

### 🤖 צוות הסוכנים, Streaming וזיכרון (`Ops Agent Service`)
| מתודה | נתיב | תיאור |
| :--- | :--- | :--- |
| `POST` | `/api/v1/ops/run` | הרצת `OpsSupervisor` / `FastOpsAgent` (תומך ב-`session_id` ו-`Semantic Cache`) |
| `POST` | `/api/v1/ops/run/stream` | הזרמת `SSE` בזמן אמת (`step`, `token`, `done`) דרך `sse_proxy.py` |
| `POST` | `/api/v1/mcp/reconnect` | חיבור מחדש לשרתי Google MCP ללא הפעלה מחדש |
| `GET` / `DELETE` | `/api/v1/ops/sessions/{session_id}` | שליפה או ניקוי של זיכרון השיחה מ-`Redis` |
| `GET` | `/api/v1/ops/preferences` | צפייה בהעדפות HITL שנלמדו מהחלטות עבר |
| `POST` | `/api/v1/ops/feedback` | הזנת משוב/העדפה ידנית לסוכנים |

### 🛡️ שער אישורים אנושי (`HITL v2 Service`)
| מתודה | נתיב | תיאור |
| :--- | :--- | :--- |
| `GET` | `/api/v1/hitl/pending` | רשימת הפעולות הממתינות לאישור (תומך ב-`X-Tenant-ID`) |
| `POST` | `/api/v1/hitl/enqueue` | הפקדת פעולה חדשה (תומך ב-`Idempotency-Key`, `ttl_seconds` ו-Policy Engine) |
| `GET` | `/api/v1/hitl/{action_id}` | צפייה בפרטי פעולה, רמת סיכון וסטטוס ביצוע |
| `PATCH` | `/api/v1/hitl/{action_id}` | עריכת `summary` או `payload` של פעולה ממתינה לפני אישור |
| `POST` | `/api/v1/hitl/{action_id}/decide` | אישור (`approve: true`) וביצוע ה-Handler או דחייה (`approve: false`) |
| `POST` | `/api/v1/hitl/{action_id}/undo` | ביטול מפצה (`Compensating Rollback`) לפעולה שבוצעה |

### 🔎 חיפוש סמנטי והיברידי (`RAG v2` & `Search Service`)
| מתודה | נתיב | תיאור |
| :--- | :--- | :--- |
| `POST` | `/api/v1/rag/ingest` | אינדוקס אינקרמנטלי (`SHA-256`) של מסמך `SPEC` ל-ChromaDB ופרסום ל-Kafka |
| `GET` | `/api/v1/rag/search?q=...` | חיפוש סמנטי וקטורי במסמכי `SPEC` |
| `GET` | `/api/v1/search/hybrid?q=...` | חיפוש היברידי חכם (`RRF` + Reranker + Citations) המשלב Elasticsearch + ChromaDB |
| `GET` | `/api/v1/search/specs?q=...` | חיפוש טקסט מלא במסמכי `SPEC` ב-Elasticsearch |
| `GET` | `/api/v1/search/events?q=...` | חיפוש בזמן אמת ביומן אירועי Kafka (`ops-events`) |
| `GET` | `/api/v1/search/reports/summary` | דוח סיכום אירועים ומסמכים מאונדקסים |

### ⏰ מתזמן Cron (`Scheduler Service`), התראות (`Notification`), MCP ו-Webhooks
| מתודה | נתיב | תיאור |
| :--- | :--- | :--- |
| `GET` / `POST` | `/api/v1/scheduler/jobs` | רשימה או יצירה של משימת `5-field Cron` מתמדת ב-`PostgreSQL` |
| `POST` / `GET` / `DELETE` | `/api/v1/scheduler/jobs/{job_id}[/trigger\|/runs]` | הפעלה מיידית, היסטוריית ריצות או מחיקת משימה מתוזמנת |
| `GET` / `POST` | `/api/v1/notifications/history`, `/test`, `/telegram/callback`, `/slack/interactive` | היסטוריית התראות, בדיקה וטיפול בכפתורי אישור מ-Telegram ו-Slack |
| `GET` / `POST` | `/api/v1/mcp/tools`, `/api/v1/mcp/rpc` | שליפת כלים וקריאות `JSON-RPC 2.0` ב-`mcp-server-service` (אכיפת `RBAC`) |
| `POST` | `/api/v1/webhooks/github`, `/api/v1/webhooks/gmail` | קליטת Webhooks מאומתי `HMAC-SHA256` / `Pub/Sub` עם טריאז' ו-`CI Self-Healing` |

---

## 🚀 הרצה מהירה עם Docker Compose

### 1. הכנת קובץ משתני הסביבה
```bash
cp .env.example .env
```
ערוך את `.env` והזן לכל הפחות את `GOOGLE_API_KEY` (מפתח Gemini). שאר המשתנים (`TELEGRAM_*`, `SLACK_*`, `GITHUB_WEBHOOK_SECRET`) אופציונליים — ללא הגדרתם השירותים עובדים במצב `dry_run` נוח לפיתוח מקומי.

### 2. הרמת כל `17` הקונטיינרים (`9` מיקרוסרוויסים + `8` תשתיות)
```bash
docker compose up -d --build
```

### 3. בדיקת תקינות וממשקי ניטור
```bash
curl http://127.0.0.1:8000/health
```

| ממשק | כתובת מקומית | הערות |
| :--- | :--- | :--- |
| **API Gateway Swagger UI** | `http://127.0.0.1:8000/docs` | נקודת הכניסה המרכזית לכל `9` השירותים |
| **Aggregated Health Check** | `http://127.0.0.1:8000/health` | מאמת שכל השירותים הפנימיים מדווחים `ok` |
| **Custom MCP Server** | `http://127.0.0.1:8008/health` | שרת `JSON-RPC 2.0` ללקוחות MCP חיצוניים |
| **Kafka UI** | `http://127.0.0.1:8080` | צפייה ב-Topics וב-`ops.dlq` |
| **Elasticsearch** | `http://127.0.0.1:9200` | אשכול `8.15` מקומי (`search-service` על פורט `8015`) |
| **Prometheus** | `http://127.0.0.1:9090` | איסוף `/metrics` מכל `9` המיקרוסרוויסים + כללי התראה |
| **Grafana (+ Tempo)** | `http://127.0.0.1:3000` | התחברות ברירת מחדל: `admin` / `admin` |

---

## ☸️ פריסה והרצה על Kubernetes (`Kustomize`)

הפרויקט כולל תצורת Kubernetes מלאה תחת `infra/k8s/` המבוססת על **Kustomize** (הן לפיתוח מקומי ב-Docker Desktop / `kind` / `minikube` והן לפריסת Production):

- **`infra/k8s/base/`**: `Namespace`, `ConfigMap`, תבנית `Secret`, כל התשתיות (`PostgreSQL StatefulSet`, `Redis`, `Kafka KRaft`, `Elasticsearch`, `Prometheus`, `Grafana`, `Tempo`), כל `9` המיקרוסרוויסים (כולל `google-oauth-token` Secret Mount, `PVC` ל-`ChromaDB`, `Readiness/Liveness Probes` ו-`Resource Limits`) ו-`Ingress`.
- **`infra/k8s/overlays/local/`**: תצורה מותאמת להרצה מקומית (`imagePullPolicy: IfNotPresent` וחשיפת `api-gateway` כ-`LoadBalancer`).
- **`infra/k8s/overlays/prod/`**: הקשחת Production הכוללת `HorizontalPodAutoscaler`, `PodDisruptionBudget` ו-`NetworkPolicies`.

### פריסה מקומית מהירה (Windows + Docker Desktop Kubernetes)
```powershell
# 1. הפעל Kubernetes בהגדרות Docker Desktop (Settings -> Kubernetes -> Enable Kubernetes)
# 2. בנה את כל 9 התמונות עם תגית build ייחודית, סנכרן Secrets מתוך .env ופרוס מחדש:
.\infra\k8s\scripts\deploy-local.ps1

# מעקב אחרי מצב ה-Pods:
kubectl -n devworkspace-ops-crew get pods -w

# אימות מניפסטים של Kustomize (ללא צורך באשכול חי):
kubectl kustomize infra/k8s/overlays/local > $null
kubectl kustomize infra/k8s/overlays/prod > $null
```

---

## 📱 חיבור בוט Telegram אישי (משימות, אישורי HITL ותזמון מ-`localhost`)

> [!TIP]
> **אין צורך ב-`ngrok` או דומיין ציבורי!** שירות `notification-service` מפעיל אוטומטית **`getUpdates` Long Polling** (`TELEGRAM_POLLING_ENABLED=true`) ברגע ש-`TELEGRAM_BOT_TOKEN` מוגדר. במצב ברירת המחדל (`TELEGRAM_AUTO_EXECUTE=false`), כל פעולת כתיבה מציגה כרטיס אישור עם כפתורי `Approve` / `Edit` / `Reject` ותומכת גם באישור/דחייה ישירים בצ'אט.

1. **צור בוט חדש בטלגרם:** פתח צ'אט עם `@BotFather`, שלח `/newbot`, וקבל את ה-`TELEGRAM_BOT_TOKEN`.
2. **שלח הודעת פתיחה לבוט שלך** (`/start`) ושלוף את ה-`chat.id` שלך:
   ```bash
   curl "https://api.telegram.org/bot<YOUR_TOKEN>/getUpdates"
   ```
3. **הוסף את המשתנים לקובץ `.env`** (לעולם אל תעלה את `.env` ל-Git!):
   ```env
   TELEGRAM_BOT_TOKEN=123456789:ABCdefGHIjklMNOpqrSTUvwxYZ
   TELEGRAM_CHAT_ID=123456789
   TELEGRAM_POLLING_ENABLED=true
   TELEGRAM_AUTO_EXECUTE=false
   ```
4. **פקודות ויכולות בצ'אט:**
   - **הודעה חופשית / `/task`:** למשל *"תבדוק מיילים דחופים ותכין טיוטת תשובה"*, *"מה יש לי ביומן היום?"*, או *"תסקור את PR #5"*.
   - **אישור, עריכה ודחייה של פעולות `HITL`:**
     - לחיצה על כפתורי **`Approve` / `Edit` / `Reject`** מתחת לכרטיס הפעולה.
     - שפה טבעית ישירה בצ'אט: **`תאשר`**, **`תאשר ושלח`**, **`תאשר הכל`**, **`דחה`**, **`בטל`**, **`בטל הכל`** (או `approve` / `reject`).
     - פקודות מפורשות: **`/pending`**, **`/approve [action_id | all]`**, **`/reject [action_id | all]`**, **`/edit <action_id> <תוכן>`**, או **Reply** ישיר לכרטיס `HITL` לעריכת התוכן (או לאישור/דחייה).
   - **מולטימודל:** שליחת **הודעה קולית** (`Voice-to-Ops`) או **צילום מסך** (`Screenshot-to-Issue`) מפעילה תמלול/ניתוח והרצת משימה אוטומטית.
   - **תזמון וניהול משימות:** `/schedule 08:30 הכן בריף בוקר`, `/schedule 60m בדוק מיילים`, `/schedule 0 9 * * 0-4 סקור PRs`, `/jobs`, `/trigger <job_id>`, `/deletejob <job_id>`, `/clear`, `/help`.

---

## 📮 אוסף Postman (`v3` — `10` תיקיות, `42` בקשות)

הפרויקט כולל אוסף Postman מובנה בעברית תחת `postman/collections/devworkspace-ops-crew/` (עם שמירה אוטומטית של משתנים כמו `action_id` ו-`job_id`):

| # | תיקייה | תכולה עיקרית |
| :---: | :--- | :--- |
| `01` | **בדיקות תקינות (`Health Checks`)** | Aggregated Health (כל `9` השירותים), Elasticsearch Cluster Health, Prometheus `/metrics` |
| `02` | **התחברות ואבטחה (`Auth & Google OAuth`)** | Google Login URL, Token Refresh, `/me`, Logout |
| `03` | **צוות הסוכנים ו-MCP (`Ops Agent Crew`)** | הרצת `OpsSupervisor`, חיבור מחדש ל-MCP, `GET/DELETE` לזיכרון שיחה והעדפות HITL |
| `04` | **שער אישורים אנושי (`HITL Gate`)** | רשימת ממתינים, הפקדת פעולות, צפייה בפרטים, `PATCH`, `Approve`, `Reject` ו-`Undo` |
| `05` | **חיפוש סמנטי (`RAG - ChromaDB`)** | אינדוקס מסמך `SPEC` חדש (ChromaDB + Kafka) וחיפוש סמנטי |
| `06` | **חיפוש טקסט מלא ודוחות (`Elasticsearch`)** | חיפוש היברידי (`RRF`), חיפוש `SPEC`, חיפוש אירועי Kafka ודוח סיכום |
| `07` | **מתזמן משימות ואוטומציה (`Scheduler`)** | רשימת משימות, יצירת משימת Cron, הפעלה ידנית, היסטוריית ריצות (`runs`) ומחיקה |
| `08` | **התראות ואישורים מהנייד (`Notifications`)** | היסטוריית התראות, שליחת התראת בדיקה, Telegram Callback ו-Slack Interactive |
| `09` | **וובהוקים בזמן אמת (`Webhooks`)** | סימולציית GitHub Webhook (`workflow_run` failure) ו-Gmail Pub/Sub Push (Base64) |
| `10` | **שרת MCP עצמאי (`Custom MCP Server`)** | שליפת כלי MCP, שאילתת Jira דרך MCP וקריאת JSON-RPC 2.0 (`tools/list`) |

---

## 🧪 הרצת טסטים, Agents Evals ובדיקות איכות

כל **`132`** הטסטים (`18` קבצי טסטים) ו-**`30`** תרחישי ה-`Agents Evals` (כולל `--mode live` עם `LLM-as-a-Judge`) רצים בצורה מבודדת ומהירה (ללא צורך בשרתי Kafka, Elasticsearch, Redis, PostgreSQL או Gemini חיצוניים):

```bash
# הרצת כלל 132 הטסטים (18 קבצי טסטים)
uv run --with-requirements requirements.txt pytest tests/ -v

# הרצת Agents Evaluation Gate (30 תרחישים: Tool Selection, Red-Team Guardrails, RAG Groundedness)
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
├── AGENTS.md / PRD.md / SPEC.md / PLAN.md / STATE.md  # מסמכי ממשל, אפיון ותיעוד מצב
├── docker-compose.yml                                 # 9 מיקרוסרוויסים + 8 תשתיות (17 קונטיינרים)
├── .env.example                                       # תבנית משתני סביבה (ללא סודות)
├── pyproject.toml                                     # הגדרות pytest ו-ruff
├── requirements.txt                                   # תלויות ראשיות להרצת טסטים ופיתוח
├── shared/                                            # ספריות משותפות לכל 9 המיקרוסרוויסים
│   ├── auth_utils.py                                  # אימות והנפקת JWT (role + tenant_id)
│   ├── rbac.py                                        # מטריצת הרשאות Multi-Tenant RBAC
│   ├── tracing.py                                     # OpenTelemetry + W3C traceparent
│   ├── errors.py                                      # טיפול שגיאות אחיד (JSON Error Schema)
│   ├── events.py                                      # KafkaEventBus + Topics + Retry & DLQ
│   ├── google_auth.py                                 # רענון אוטומטי של Google OAuth 2.0 Token
│   ├── observability.py                               # X-Correlation-ID + מדדי Prometheus
│   └── schemas.py                                     # מודלי Pydantic משותפים
├── services/                                          # 9 מיקרוסרוויסי הפרודקשן
│   ├── api_gateway/                                   # :8000 — Proxy, RBAC, Rate Limit, SSE, Webhooks
│   ├── auth_service/                                  # :8001 — Google OAuth 2.0, JWT, Token Refresh
│   ├── hitl_service/                                  # :8002 — HITL v2 (Policy, PATCH, TTL, Undo)
│   ├── rag_service/                                   # :8003 — RAG v2 (SHA-256 Sync, ChromaDB, Reranker)
│   ├── ops_agent_service/                             # :8004 — 5 Agents + FastOpsAgent, Guardrails, Cache, Router, CI Healer
│   ├── search_service/                                # :8015->8005 — Elasticsearch + Hybrid Search (RRF)
│   ├── scheduler_service/                             # :8006 — Persistent PostgreSQL Cron + Run History
│   ├── notification_service/                          # :8007 — Telegram HITL/NL/Multimodal Bot + Slack
│   └── mcp_server_service/                            # :8008 — Custom MCP Server (JSON-RPC 2.0 + RBAC)
├── evals/                                             # מסגרת Agents Evals (30 תרחישים + LLM-Judge)
├── infra/
│   ├── k8s/{base,overlays/local,overlays/prod,scripts}/ # מניפסטי Kubernetes Kustomize + deploy-local.ps1
│   ├── grafana/provisioning/                          # דשבורדים ו-Datasources (Prometheus + Tempo)
│   ├── postgres/init-dbs.sql                          # יצירת auth_db, hitl_db, scheduler_db
│   └── prometheus/{prometheus.yml,alert_rules.yml}    # Scrape ל-9 השירותים + כללי התראה
├── postman/                                           # אוסף Postman v3 (10 תיקיות, 42 בקשות)
└── tests/                                             # 132 טסטים (18 קבצי בדיקות)
```
