<div align="center">

# 🚀 DevWorkspace Ops Crew

### מערכת Multi-Agent אוטונומית ומאומתת (10 מיקרוסרוויסים + 29 סוכני Agno 2.5+ + Unified MCP Gateway עם 27 כלים + 26 חיבורי MCP חיצוניים Read-Only מוגני Firewall + 30 נושאי Kafka + A2A v1.0.1 + DBOS Transact + MongoDB Audit & Replay) עם MCP Security Firewall, Sandboxed CI Healer, Playbook DAG Compiler, Service Catalog, Bilingual RAG, Adversarial Consensus, Nightly Red-Team Fuzzer, אוואטר Simli ובוט Telegram קולי חכם

[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-10%20Microservices-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Agno Multi-Agent](https://img.shields.io/badge/Agno%202.5%2B-29%20AI%20Agents%20%2B%2027%20MCP%20Tools-6366F1?style=for-the-badge&logo=openai&logoColor=white)](https://github.com/agno-agi/agno)
[![Phase 10 Hardening & Autonomy](https://img.shields.io/badge/Phase%2010-200--LOC%20Gate%20%2B%2027%20MCP%20%2B%2030%20Kafka-059669?style=for-the-badge)](#-שלב-10--enterprise-hardening-verified-autonomy--intelligence-upgrade)
[![A2A v1.0.1 + DBOS](https://img.shields.io/badge/A2A%20v1.0.1%20%2B%20DBOS-Durable%200%25%20Dupes-7C3AED?style=for-the-badge)](#-שלב-7--פלטפורמת-autonomous-engineering--ops)
[![Apache Kafka](https://img.shields.io/badge/Apache%20Kafka-KRaft%20%2B%20DLQ-231F20?style=for-the-badge&logo=apachekafka&logoColor=white)](https://kafka.apache.org/)
[![Elasticsearch + ChromaDB](https://img.shields.io/badge/Hybrid%20Search-ES%208.15%20%2B%20ChromaDB%20RRF-005571?style=for-the-badge&logo=elasticsearch&logoColor=white)](https://www.elastic.co/)
[![PostgreSQL 16](https://img.shields.io/badge/PostgreSQL-16%20(3%20DBs%20%2B%20DBOS)-4169E1?style=for-the-badge&logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![MongoDB 7](https://img.shields.io/badge/MongoDB-7%20(Audit%20%2B%20Replay)-47A248?style=for-the-badge&logo=mongodb&logoColor=white)](https://www.mongodb.com/)
[![Redis 7](https://img.shields.io/badge/Redis-7%20(Memory%20%2B%20Rate%20Limit)-DC382D?style=for-the-badge&logo=redis&logoColor=white)](https://redis.io/)
[![Prometheus & Grafana](https://img.shields.io/badge/Observability-Prometheus%20%2B%20Grafana%20%2B%20Tempo-E6522C?style=for-the-badge&logo=prometheus&logoColor=white)](https://prometheus.io/)
[![Kubernetes & Docker](https://img.shields.io/badge/K8s%20%2B%20Docker-devworkspace--ops--crew-2496ED?style=for-the-badge&logo=kubernetes&logoColor=white)](https://kubernetes.io/)
[![Simli Avatar & Voice](https://img.shields.io/badge/Telegram-Voice%20%2B%20Simli%20Mini%20App-0EA5E9?style=for-the-badge&logo=telegram&logoColor=white)](#-אוואטר-simli-ומענה-קולי-בעברית-בטלגרם)
[![Tests](https://img.shields.io/badge/Pytest-288%20Passing-22C55E?style=for-the-badge&logo=pytest&logoColor=white)](#-הרצת-טסטים-agents-evals-ובדיקות-איכות)
[![Evals Gate](https://img.shields.io/badge/Agents%20Evals-80%2F80%20Deterministic%20%2B%20Red--Team%20Fuzzer-8B5CF6?style=for-the-badge)](#-הרצת-טסטים-agents-evals-ובדיקות-איכות)
[![Runtime & K8s Audit](https://img.shields.io/badge/Runtime%20%26%20K8s%20Audit-22%2F22%20Passing-10B981?style=for-the-badge)](#-הרצת-טסטים-agents-evals-ובדיקות-איכות)
[![Ruff](https://img.shields.io/badge/Lint-Ruff%20Clean-D7FF64?style=for-the-badge&logo=ruff&logoColor=black)](#-הרצת-טסטים-agents-evals-ובדיקות-איכות)

[יכולות מרכזיות](#-יכולות-מרכזיות) • [שלב 9 — Finance & Autonomous](#-שלב-9--finance-intelligence--autonomous-self-improving-platform) • [שלב 8 — Life-Ops & Weather](#-שלב-8--personal-business--lifestyle-ops) • [שלב 7 — סוכנים אוטונומיים](#-שלב-7--פלטפורמת-autonomous-engineering--ops) • [ארכיטקטורה](#-ארכיטקטורת-המערכת) • [קטלוג שירותים](#-קטלוג-מיקרוסרוויסים-ותשתיות) • [צוות הסוכנים](#-צוות-הסוכנים-opssupervisor--29-סוכנים) • [אירועי Kafka](#-ארכיטקטורת-אירועים-kafka--dlq) • [הפעלה מהירה](#-הרצה-מהירה-עם-docker-compose) • [Kubernetes](#-פריסה-והרצה-על-kubernetes-kustomize) • [בדיקות ו-Evals](#-הרצת-טסטים-agents-evals-ובדיקות-איכות)

</div>

---

## ✨ יכולות מרכזיות

מערכת `DevWorkspace Ops Crew` מאחדת אוטומציה יומיומית של **Gmail**, **Google Drive**, **Google Calendar**, **GitHub**, **Notion**, **Slack**, **SRE**, **AppSec**, **FinOps**, **Life-Ops** ו-**Finance & Markets Intelligence** מעל ארכיטקטורת **`10` מיקרוסרוויסים** מונחית-אירועים (`Event-Driven`, **`26` נושאי Kafka**), עם **`29` סוכני Agno 2.5+** (`5` סוכני ליבה + `7` משלב 7 + `13` משלב 8 + `2` משלב 9 + `OpsSupervisor` & `FastOpsAgent`), **`24` כלי MCP פנימיים**, **`26` חיבורי MCP חיצוניים Read-Only**, ושער אישורים אנושי (`HITL v2`) המאפשר אישור, עריכה או דחייה בלחיצת כפתור או בהודעה קולית מ-**Telegram**, **WhatsApp Cloud API** או **Slack**.

| יכולת | תיאור |
| :--- | :--- |
| 🤖 **מצב היברידי: 12 סוכנים (`Agno 2.5+`) + `FastOpsAgent`** | תזמור אוטונומי דרך `OpsSupervisor` במצבי **`mode="route"`** (ניתוב ישיר חוסך `30%–50%` RPM) ו-**`mode="tasks"`** (פירוק משימות רב-סוכני), הכולל 5 סוכני ליבה + 7 סוכני שלב 7, לצד **`FastOpsAgent`** אחוד ומהיר לטלגרם (`OPS_FAST_SINGLE_AGENT_FOR_TELEGRAM=true`). |
| 🛡️ **שער אישורים (`HITL v2`) + 6 מדיניות שלב 7** | כל פעולת כתיבה (`gmail_draft`, `drive_move`, `calendar_event_create`, `github_issue`, `github_pr_review` ו-6 פעולות שלב 7: `save_learning`, `sre_deployment_rollback`, `security_cve_patch_pr`, `finops_router_policy_update`, `docs_drift_pr`, `release_publish_tag`) עוברת דרך `hitl-service` עם Policy Engine (`LOW`/`MEDIUM`/`HIGH`), תיעוד ב-`PostgreSQL`/`Kafka`, תמיכת Undo/Edit ורענון טוקן `Google OAuth` אוטומטי (`shared/google_auth.py`). |
| 📱 **בוט משימות ותזמון חי ב-`Telegram` & `Slack`** | `notification-service` מאזין ל-`getUpdates` (`message` + `callback_query`) לעבודה חלקה על `localhost` ללא `ngrok` — תומך במשימות חופשיות, `/schedule`, `/jobs`, `/trigger`, `/deletejob`, `/pending`, `/email`, `/clear` וכפתורי `Approve / Edit / Reject`. בכל לחיצה על **`Approve`** מופק אוטומטית דו"ח **`PDF` מעוצב בעברית ל-Google Drive** (`TELEGRAM_PDF_ON_APPROVE_ENABLED=true`) ונשלח **מייל סיכום ל-Gmail** (`TELEGRAM_EMAIL_NOTIFICATIONS_ENABLED=true`) עם הקישור לדרייב. |
| 🧠 **זיכרון תלת-שכבתי (`Redis` + `Learned Memory` + `Bi-Temporal Graph`)** | היסטוריית שיחה והעדפות HITL ב-`Redis`, זיכרון תובנות ארוך-טווח ב-`ChromaDB` (`Agno Learned Memory`, מוגן HITL), ו-`Bi-Temporal Knowledge Graph` המקשר `Service ↔ Repo ↔ Owner ↔ SPEC ↔ Incident`. |
| ⏰ **מתזמן Cron מתמיד + 5 זרימות פרואקטיביות (`PostgreSQL`)** | `scheduler-service` שומר משימות (`scheduled_jobs`) והיסטוריית ריצות (`job_runs`) ב-`scheduler_db`, כולל 5 משימות 24/7 משלב 7 (`operator_sweep_15m`, `pre_meeting_dossier`, `weekly_dlq_postmortem`, `daily_cve_sweep`, `post_deploy_canary`). |
| 🔎 **חיפוש היברידי חכם (`RRF`)** | שילוב `Reciprocal Rank Fusion` בין חיפוש סמנטי (`ChromaDB RAG`) לחיפוש טקסט מלא (`Elasticsearch 8.15`) + אינדוקס בזמן אמת של אירועי Kafka. |
| ⚡ **Webhooks בזמן אמת (`GitHub`, `Gmail`, `Alertmanager`)** | קליטת `GitHub Webhooks` מאומתי `HMAC-SHA256`, התראות `Gmail Pub/Sub Push` (פענוח Base64) והתראות `Prometheus Alertmanager` עם הזנקת `IncidentSREAgent` ופרסום ל-Kafka. |
| 📊 **ניטור מלא (`Observability` + `OpenTelemetry`)** | `X-Correlation-ID` + `W3C traceparent` (`shared/tracing.py`) בכל 10 המיקרוסרוויסים ל-`Grafana Tempo`, מדדי `/metrics` ל-`Prometheus` + `alert_rules.yml`, דשבורדים מוזנים אוטומטית ב-`Grafana` (`ops_crew_overview.json`), `Kafka UI` ו-`Dead Letter Queue` (`ops.dlq`). |
| 🚀 **שלב 5 — Enterprise AI Platform** | **SSE Streaming** (`POST /api/v1/ops/run/stream` + Live Telegram Progress), **Semantic Cache** (`Redis`) + **Model Fallback Router**, **HITL v2** (Policy Engine `LOW/MEDIUM/HIGH`, `PATCH` Edit, `Idempotency-Key`, TTL & Undo), **Telegram Multimodal** (`Voice` & `Screenshots`), **CI Self-Healing** (`ci.diagnosis.ready`), **RAG v2** (`SHA-256` Incremental Sync + Post-RRF Reranker & Citations), **Hybrid Evals** (`LLM-as-a-Judge` + Nightly Regression), ו-**Multi-Tenant RBAC** (`admin`/`developer`/`viewer`). |
| 🕰️ **שלב 6 — Audit & Time-Travel Replay (`MongoDB 7`)** | מיקרוסרוויס #10 (`audit-service :8009`) הצורך פאסיבית את כל אירועי Kafka (`ALL_TOPICS`) אל `MongoDB 7` (`domain_events` + `agent_runs`), חושף ציר זמן מאוחד לפי `trace_id`, דוחות **MongoDB Aggregation** (עלויות, HITL, Guardrails), **Time-Travel Replay** (`dry_run` / `live` + Unified Diff) וייצוא ישיר ל-`evals/datasets/` (`JSONL`), עם אכיפת `RBAC` (`admin`/`developer`) ובידוד `tenant_id`. |
| 🔌 **שלב 5.5 — Unified MCP Gateway (`JSON-RPC 2.0`)** | הפיכת `mcp-server-service :8008` לשער MCP אחוד עבור סוכני `ops-agent-service` (`UnifiedMCPClient`) ולקוחות IDE (`Cursor` / `Claude Code`): תמיכה מלאה ב-**MCP Prompts** (`prompts/list`, `prompts/get`), **Dynamic Resource Templates** (`workspace://specs/{doc_id}`, `workspace://hitl/{action_id}`, `workspace://events/topic/{topic}`), **`17` כלי MCP** (כולל 6 כלי SRE ואבטחה משלב 7), אכיפת RBAC ומדדי Prometheus + פאנלי Grafana ייעודיים. |
| 🤖 **שלב 7 — Autonomous Engineering & Ops Platform** | **7 סוכנים אוטונומיים חדשים**, **5 זרימות עבודה פרואקטיביות 24/7**, **Tool Output Budgeting** (`4,000` תווים), **HITL-Gated Agno Learned Memory**, **DBOS Transact Durable Execution** (`0%` כפילות צעדים), שער **A2A v1.0.1** (`/.well-known/agent-card.json` חתום JWS + `/api/v1/a2a/tasks` SSE & `input-required`), **Bi-Temporal Knowledge Graph** ו-**6 מדיניות HITL חדשות**. |
| 🌍 **שלב 8 — Personal, Business & Lifestyle Ops (+8.6 Tomorrow.io)** | **13 סוכנים חדשים (27 סה"כ)** במצב `route`, חיבורי MCP חיצוניים פעילים ומאומתים (`Notion`, `Slack`, `Todoist`, `YouTube`, `Airbnb` עם `--ignore-robots-txt`, **`Tomorrow.io MCP App`** ב-`streamable-http` ללא מפתח API עם 9 כלי `tio_mcp_apps_*`, `Spotify`), **17 מדיניות HITL חדשות** (`LOW`–`CRITICAL`), **4 עבודות Cron** (`lifeops_jobs.py` מחוברות ל-`runner.py`), **4 כלי MCP Gateway חדשים (21 סה"כ)**, **`57/57` Evals** ו-**13 תיקיות Postman (`66` בקשות)**. |
| 💹 **שלב 9 — Finance Intelligence & Autonomous Platform** | **29 סוכנים סה"כ** (`MarketAndPortfolioWatcherAgent` + `ExpenseAndCashflowAnalystAgent`), **`Tiingo MCP` חי** (`services/ops_agent_service/tiingo_mcp_server.py`) ו-**`Jira Cloud MCP` חי** (`services/ops_agent_service/jira_mcp_server.py`) מחוברים ל-`FastOpsAgent` בטלגרם וב-`Kubernetes`, **24 כלי MCP Gateway**, **26 נושאי Kafka**, **Self-Improving HITL Loop**, **Event-Driven Kafka Swarms** (`60s` Debounce), **Voice-First Daily Briefing** (`07:30`), פקודות מובייל `/ops status|cost|market|restart`, פאנלי Grafana 21–24 ו-**67/67 Evals**. |
| 🛡️ **שלב 10 — Enterprise Hardening, Verified Autonomy & Intelligence** | **שער CI קשיח `<=200` שורות** (`scripts/check_line_limits.py`, `0` חריגות), **MCP Security Firewall** (חתימת `SHA-256` וזיהוי Rug Pull), **Sandboxed CI Healer** (`E2B`/`Docker`/`Mock`), **Extended HITL Rollback + `/approve_low`**, **Bilingual RAG & Reranker**, **Dense Semantic Cache** עם בידוד `tenant_id`, **Persistent KG + Multi-Hop BFS** (`Alembic 002`), **ModelRouter Context Caching & EWMA**, **NL-to-Playbook DAG Compiler** (`POST /api/v1/playbooks/compile`), **Service Catalog & Scorecards** (`GET /api/v1/catalog/scorecards`, **27 כלי MCP Gateway**), **Smart Hebrew Voice Summarizer** (`25–35s`), **Adversarial Consensus**, **Nightly Red-Team Fuzzer**, **30 נושאי Kafka**, פאנלי Grafana **25–28**, תיקייה **15** ב-Postman ו-**80/80 Evals**. |

---

## 🔌 חיבורי MCP פעילים ומאומתים בפועל (`Kubernetes` + `Telegram`)

הטבלה הבאה מרכזת **רק את השרתים והחיבורים שמחוברים, פרוסים ועובדים בפועל** בפוד `ops-agent-service` ב-`Kubernetes` (`devworkspace-ops-crew`) ובבוט הטלגרם (`FastOpsAgent`):

| # | שירות / שרת | אופן חיבור בפועל | כלים פעילים (`Read-Only` + `HITL` לכתיבה) |
| :---: | :--- | :--- | :--- |
| `1` | **Unified MCP Gateway** | `HTTP JSON-RPC 2.0` (`http://mcp-server-service:8008`) | `27` כלי MCP פנימיים (RAG, Search, GitHub, SRE, Life-Ops, Finance, Catalog, Blast Radius, Playbooks) |
| `2` | **Tiingo Finance MCP** | `stdio` (`services/ops_agent_service/tiingo_mcp_server.py`) | `get_stock_price`, `get_crypto_price`, `get_fx_rate` (`USDILS` חי), `get_financial_news` |
| `3` | **Jira Cloud MCP** | `stdio` (`services/ops_agent_service/jira_mcp_server.py`) | `list_projects`, `search_issues`, `get_issue` |
| `4` | **Airbnb MCP** | `stdio` (`@openbnb/mcp-server-airbnb --ignore-robots-txt`) | `airbnb_search`, `airbnb_listing_details` |
| `5` | **PostgreSQL MCP** | `stdio` (`@modelcontextprotocol/server-postgres`) | `query` (Read-Only מול `postgres:5432/hitl_db`) |
| `6` | **Notion MCP** | `stdio` (`@notionhq/notion-mcp-server`) | `API-post-search`, `API-retrieve-a-page`, `API-retrieve-page-markdown`, `API-get-block-children`, `API-query-data-source`, `API-retrieve-a-database` |
| `7` | **Slack MCP** | `stdio` (`@modelcontextprotocol/server-slack`) | `slack_list_channels`, `slack_get_channel_history`, `slack_get_thread_replies`, `slack_get_users`, `slack_get_user_profile` |
| `8` | **Todoist MCP** | `stdio` (`@abhiz123/todoist-mcp-server`) | `todoist_get_tasks` |
| `9` | **Weather (Tomorrow.io) MCP** | `streamable-http` (`https://api.tomorrow.io/v4/weather-intelligence/mcp`) | `9` כלי `tio_mcp_apps_*` (תחזית, `AQI`, אבקנים, שריפות) |
| `10` | **GitHub** | `stdio` (`@modelcontextprotocol/server-github`) + GitHub REST API חי | קריאת Issues/PRs/Commits + פתיחת Issue וביקורת PR דרך `HITL` |
| `11` | **Spotify & YouTube** | `stdio` (`@darrenjaws/spotify-mcp`) + `youtube-transcript-api` | קריאת פלייליסטים ב-Spotify + תמלול וקישורי YouTube חינמיים |
| `12` | **Google Workspace (Live API)** | `Google OAuth 2.0` ישיר (`Gmail`, `Google Drive`, `Google Calendar`) | קריאת מיילים/קבצים/יומן + טיוטות, שליחת מייל, העלאת PDF ואירועי יומן דרך `HITL` |

---

## 💹 שלב 9 — Finance Intelligence & Autonomous Self-Improving Platform

שלב 9 הופך את `DevWorkspace Ops Crew` לפלטפורמה פיננסית ותפעולית אוטונומית ולומדת 24/7 (`29` סוכנים, `26` מחברי MCP Read-Only, `24` כלי MCP Gateway, `26` נושאי Kafka, `67/67` Evals ו-`288` טסטים עוברים):

### 📊 רכיבי ויכולות שלב 9

| תחום | מודול / שירות | יכולת עיקרית ומנגנוני הגנה |
| :--- | :--- | :--- |
| **Tiingo & Coupler.io MCP (Read-Only)** | `ops_agent_service/mcp_connectors_finance.py`, `mcp_server_service/tools_finance.py` | 2 מחברי MCP פיננסיים חדשים (`26` סה"כ) עם `Read-Only Allowlist` קשיח, Redis Cache (`300s` TTL), `In-Memory Fallback` ו-3 כלי Gateway (`get_market_snapshot`, `get_fx_rate_ils`, `analyze_cashflow_variance` — `24` סה"כ). |
| **2 סוכני Finance & Markets** | `ops_agent_service/agents_finance_markets.py`, `scheduler_service/phase9_jobs.py` | `MarketAndPortfolioWatcherAgent` (ניטור Watchlist ושערי `USD/ILS`, התראה ב-`>=3%`) ו-`ExpenseAndCashflowAnalystAgent` (הצלבת `Coupler.io` + `Stripe` + `Gmail`, איתור מנויים כפולים וסטיית תקציב `>15%`) + עבודות Cron `market_watch_30m` ו-`weekly_cashflow_audit`. |
| **Self-Improving HITL Loop** | `audit_service/hitl_feedback.py`, `ops_agent_service/learned_memory.py` | האזנה ל-`hitl.action.decided`; על כל `rejected` או `edited=true` סימון `eval_candidate=true` ב-MongoDB 7, הרצת Counterfactual Replay ופרסום `hitl.feedback.distilled` להצעת `save_learning` (`MEDIUM` HITL) — **ללא כתיבה אוטומטית לזיכרון**. |
| **Event-Driven Kafka Swarms** | `ops_agent_service/event_swarm_router.py` | נתב אירועים חי המאזין ל-`webhook.gmail.received`, `webhook.github.received`, `market.threshold.breached` ו-`finance.cashflow.anomaly` עם `60s` Redis Debounce, שרשור `X-Tenant-ID` ועטיפת `<untrusted_data>`. |
| **Voice-First Daily Briefing & Voice HITL** | `notification_service/services/voice_briefing.py`, `scheduler_service/phase9_jobs.py` | תדריך בוקר קולי בעברית (`07:30`, `morning_voice_briefing_0730`) המשלב מזג אוויר (ראשון לציון), יומן, PRs, שער `USD/ILS` ו-HITL פתוחים; אישור/דחייה קוליים מותרים ישירות רק ל-`LOW`/`MEDIUM` וחוסמים `HIGH`/`CRITICAL` ללא `action_id` + ביטוי אישור מפורש. |
| **24/7 Mobile `/ops` Control** | `notification_service/services/ops_commands.py`, `hitl_service/handlers_phase9.py` | פקודות טלגרם `/ops status`, `/ops cost`, `/ops market` ו-`/ops restart <service>` — `restart` מוגבל ל-`admin` RBAC, מאומת מול Allowlist של 10 השירותים הקנוניים, ומופקד כ-`CRITICAL` HITL (`allow_auto_approve=false`, `ttl_seconds=600`). |

### 🔧 משתני סביבה של שלב 9 (`.env.example` / `docker-compose.yml` / `infra/k8s/base/configmap.yaml`)

| משתנה | ברירת מחדל | תיאור |
| :--- | :--- | :--- |
| `MCP_TIINGO_CMD` / `TIINGO_API_KEY` | ריק (`In-Memory Fallback`) | פקודת הרצה ומפתח API עבור `Tiingo MCP` (Read-Only) |
| `MCP_COUPLER_URL` / `COUPLER_API_TOKEN` | ריק (`In-Memory Fallback`) | כתובת וטוקן עבור `Coupler.io MCP` (Read-Only) |
| `MARKET_WATCHLIST` | `USDILS,NVDA,MSFT,BTCUSD` | רשימת נכסים ושערי מט"ח לניטור שוטף |
| `MARKET_ALERT_THRESHOLD_PCT` | `3.0` | סף שינוי יומי באחוזים להפקת `market.threshold.breached` |
| `EVENT_SWARM_DEBOUNCE_SECONDS` | `60` | חלון Debounce בשניות למניעת סערת ריצות LLM באירועי Kafka |
| `VOICE_BRIEFING_CRON` | `30 7 * * 0-5` | תזמון תדריך בוקר קולי בעברית (`Asia/Jerusalem`) |
| `OPS_CONTROL_MODE` | `mock` (`mock` \| `docker` \| `k8s`) | מצב ביצוע עבור `ops_service_restart` ב-`hitl-service` |

---

## 🌍 שלב 8 — Personal, Business & Lifestyle Ops

שלב 8 מרחיב את `DevWorkspace Ops Crew` לצוות **Personal, Business & Lifestyle Ops** מלא עם **27 סוכנים** בצוות `OpsSupervisor` (מצב `route` חסכוני ב-RPM) ו-**8 חיבורי MCP חיצוניים פעילים ומאומתים** (`Notion`, `Slack`, `Todoist`, `YouTube`, `Canva`, `Airbnb`, `Weather`, `Spotify`) — זמינים ישירות גם ב-`FastOpsAgent` בטלגרם, עם שליטה מלאה מ-**Telegram** ו-**Slack**.

### 🔌 8 שרתי ה-MCP הפעילים של שלב 8 (לצד 6 שירותי הליבה)

| קטגוריה | שירותים פעילים | אופן חיבור | יכולות עיקריות בטלגרם |
| :--- | :--- | :--- | :--- |
| **Core Life-Ops (4)** | `Notion`, `Slack`, `Todoist`, `YouTube` | `stdio` (`@notionhq/notion-mcp-server`, `@modelcontextprotocol/server-slack`, `@abhiz123/todoist-mcp-server`, `youtube-transcript-api`) | חיפוש דפי Notion, הודעות Slack, קריאת משימות Todoist, ותמלול/פלייליסטים חינמיים ב-YouTube |
| **Creative & Lifestyle (3)** | `Airbnb`, `Weather` (**Tomorrow.io**), `Spotify` | `streamable-http` (`https://api.tomorrow.io/v4/weather-intelligence/mcp` ללא מפתח API) + `stdio` (`@openbnb/mcp-server-airbnb --ignore-robots-txt`, `@darrenjaws/spotify-mcp`) | חיפוש לינה חי ב-Airbnb, **תחזית מזג אוויר, AQI, אבקנים ושריפות (Tomorrow.io)** ו-Spotify |

### 🌦️ שלב 8.6 — Tomorrow.io MCP App Weather Intelligence

- **חיבור `streamable-http` ללא מפתח API (`100% Read-Only`):** חיבור ישיר ל-`https://api.tomorrow.io/v4/weather-intelligence/mcp` עם **`9` כלי `tio_mcp_apps_*`** (`show_upcoming`, `show_summary`, `show_current_6`, `show_aqi_mini`, `show_aqi_6`, `show_aqi_pollen`, `show_aqi_pollutant`, `show_fire`, `list_widgets`) דרך `services/ops_agent_service/weather_mcp_bridge.py` (עוקף `ping_session` ומעביר `structuredContent` מלא ל-Gemini).
- **לקוח משותף + Cache 15 דקות (`shared/weather_client.py`):** מטמון **Redis (`900s` TTL)** במפתח `weather:tio:{lat}:{lng}` ו-Fallback שקט (`in_memory_fallback`) בעת `429`/Timeout/שגיאת רשת; מחובר ל-`tools_lifeops.py` ולתדריך הבוקר היומי (`daily_morning_brief` כולל הזרקה ל-`weather_summary` ול-`voice_summary_he`).
- **5 מצבי פקודת `/weather` מהירה בטלגרם (`weather_command.py`, `fast_mode=True`):**
  - `/weather` — תחזית יומית, השוואה לאתמול ו-`AQI` לברירת המחדל **ראשון לציון (`31.9730, 34.7925`, `units="metric"`)** עם התראות פעולה בראש ההודעה בעברית.
  - `/weather <עיר>` — תחזית + השוואה לאתמול + `AQI` לכל עיר.
  - `/weather <עיר1>, <עיר2>, ...` (`2–6` ערים) — השוואת מזג אוויר במקביל (`tio_mcp_apps_show_current_6`).
  - `/weather aqi [עיר]` — מדד `AQI`, מזהמים (`PM2.5`/`PM10`/`O3`), אבקנים (`tio_mcp_apps_show_aqi_pollutant` + `tio_mcp_apps_show_aqi_pollen`) והמלצת ריצה בחוץ בעברית.
  - `/weather fire <עיר1>, <עיר2>` — מדד סיכון שריפות (`FWI`) ורוחות (`tio_mcp_apps_show_fire`).
- **תמיכה מלאה ב-Docker Compose ו-Kubernetes:** מוגדר ב-`docker-compose.yml` וב-`infra/k8s/base/configmap.yaml` (`devworkspace-config`, תגית תמונה `:phase86`).

### ⚙️ 4 עבודות Cron, 4 כלי MCP Gateway ו-17 מדיניות HITL

- **4 עבודות Cron (`services/scheduler_service/lifeops_jobs.py` + `runner.py`):** תדריך בוקר יומי (`08:00`), ביקורת קבלות שבועית (ראשון `09:00`), סריקת Follow-Up ללידים (פעמיים בשבוע), ובדיקת פגישות פיזיות ונסיעה (`commute_meeting_check` כל `15m`).
- **4 כלי MCP Gateway חדשים (`services/mcp_server_service/tools_lifeops.py` — 21 כלים סה"כ):** `morning_brief_digest`, `receipt_audit_summary`, `lead_followup_scan`, `commute_weather_check`.
- **17 מדיניות HITL חדשות (`services/hitl_service/policies.yaml` + `handlers_phase8.py`):** כולל **`canva_create_design`** (`HIGH`, `allow_auto_approve: false`) ו-**`canva_export_design`** עם ביצוע חי מול Canva MCP דרך `POST /api/v1/ops/canva/execute` ו-`timeout=120s` ב-`notification-service`.
- **מוכנות מלאה ל-Kubernetes (`infra/k8s/`):** `startupProbe` (`180s`) ו-`limits.memory: 2Gi` ב-`ops-agent-service`, ו-`initContainer` (`copy-mcp-auth`) להעתקת `mcp-remote-auth` ל-`emptyDir` הניתן לכתיבה עבור Canva MCP.

---

## 🚀 שלב 7 — פלטפורמת Autonomous Engineering & Ops

שלב 7 הופך את `DevWorkspace Ops Crew` ממערכת מגיבה (Reactive) ל-**Autonomous Engineering & Ops Platform** מלאה הפועלת 24/7 תחת אבטחת HITL, עמידות לנפילות ותקני Agentic Protocols (`MCP` + `A2A v1.0.1`).

### 🤖 7 הסוכנים האוטונומיים של שלב 7 + `OpsSupervisor` (`Agno 2.5+`)

> [!IMPORTANT]
> **`OpsSupervisor` (`Agno 2.5+`):** תומך דינמית ב-**`mode="route"`** (ניתוב ישיר לסוכן המומחה בבקשות חד-דומייניות — חוסך `30%–50%` מקריאות ה-RPM) וב-**`mode="tasks"`** (פירוק משימות רב-סוכני משותף למשימות מורכבות כמו Release Gate או Post-Incident Investigation, כולל `fallback_models`).

| # | סוכן | מודול | תחומי אחריות וכלים | פעולת HITL מוצעת (`Risk`) |
| :---: | :--- | :--- | :--- | :--- |
| `1` | 🚨 **`IncidentSREAgent`** | `agents_sre.py` | חקירה אוטונומית של התראות `Alertmanager`/Prometheus, שליפת `Tempo` Traces, בדיקת `ops.dlq` והצלבה מול Commits אחרונים ב-GitHub וריצות `audit-service`. | `sre_deployment_rollback` (`HIGH`) / `github_issue` (`MEDIUM`) |
| `2` | 🛡️ **`AppSecTriageAgent`** | `agents_security.py` | סריקת `requirements.txt`, `uv.lock` ו-`Dockerfile` מול פיד OSV/GitHub Advisories ודירוג לפי חשיפה אמיתית (`Reachability` מול `ingress.yaml`). | העברה אוטומטית ל-`FalsifierAgent` |
| `3` | 🧪 **`FalsifierAgent`** | `agents_security.py` | הרצת **Falsification Pass** עצמאי להפרכת False Positives וצירוף הוכחת Reachability לכל ממצא `CRITICAL`/`HIGH` (סריקה חלקית לעולם לא תדווח כ"ירוקה"). | `security_cve_patch_pr` (`HIGH`) |
| `4` | 💰 **`FinOpsTokenGuardianAgent`** | `agents_governance.py` | ניטור עלויות LLM, צריכת טוקנים ו-Cache Hit Rate מ-MongoDB Aggregation (`audit-service`) ומ-Prometheus; זיהוי חריגות (`>150%` מהבייסליין) לפי `tenant_id` וסוכן. | `finops_router_policy_update` (`MEDIUM`) |
| `5` | 📐 **`SpecDriftAndDocsAgent`** | `agents_governance.py` | בדיקה אוטומטית בכל מיזוג PR של פערים בין קוד חדש לבין `SPEC.md`, אוסף ה-Postman ותקרת 200 השורות (`AGENTS.md`), ואינדוקס מחדש ב-`rag-service`. | `docs_drift_pr` (`MEDIUM`) |
| `6` | 🚢 **`ReleaseCaptainAgent`** | `agents_governance.py` | איסוף ראיות שחרור (`run_evals_suite`, `run_targeted_tests`, אפס `HIGH` HITL פתוחים, `ops.dlq` נקי), הפקת Release Notes + PDF ל-Drive ואימות Post-Deploy Canary. | `release_publish_tag` (`HIGH`) |
| `7` | 🎙️ **`MeetingIntelAgent`** | `agents_governance.py` | קליטת תמלולי פגישות או הקלטות קוליות (`multimodal.py`), חילוץ החלטות ו-Action Items חוצי-פגישות והפקדת חבילת פעולות ב-HITL. | `github_issue`, `calendar_event_create`, `gmail_draft` (`LOW`–`MEDIUM`) |

### ⏰ 5 זרימות עבודה פרואקטיביות (`services/scheduler_service/operator_jobs.py`)

| מזהה משימה | טריגר / תדירות | תיאור הפעילות האוטונומית |
| :--- | :--- | :--- |
| **`operator_sweep_15m`** | כל 15 דקות (`*/15 * * * *`) | סריקת בריאות 24/7 (Operator Mode) של Prometheus, `ops.dlq` וזמינות 10 המיקרוסרוויסים עם פתיחת חקירת SRE אוטומטית בחריגה. |
| **`pre_meeting_dossier`** | 30 דקות לפני פגישה | איסוף אוטומטי של הקשר ממיילים, מסמכי `SPEC` ב-RAG ו-PRs פתוחים עבור משתתפי הפגישה הקרובה ביומן. |
| **`weekly_dlq_postmortem`** | שבועי (Cron) | ניתוח מרוכז של הודעות `ops.dlq`, הפקת דו"ח Postmortem וייצוא תרחישי כשל ישירות ל-`evals/datasets/`. |
| **`daily_cve_sweep`** | יומי (Cron) | סריקת תלויות ו-Dockerfiles מול OSV + בדיקת Ingress Reachability + אימות באמצעות `FalsifierAgent`. |
| **`post_deploy_canary`** | לאחר Deployment (10 דקות) | בדיקת שיעורי שגיאות, Latency ו-Traces ב-Tempo למשך 10 דקות לאחר פריסה והמלצת Rollback ב-HITL בעת רגרסיה. |

### ⚙️ שדרוגי פלטפורמה ותשתית סוכנים

| רכיב | מודול / נקודת קצה | תיאור הנדסי וערכי סף מאומתים |
| :--- | :--- | :--- |
| ✂️ **Tool Output Budgeting** | `services/ops_agent_service/output_budget.py` | Middleware דטרמיניסטי המגביל פלט כלי ל-**`4,000` תווים**: שומר שורות `ERROR`/`WARN`, 20 שורות ראשונות ו-20 אחרונות ומצרף מטא-דאטה של השורות שסוננו — מונע ניפוח Context ו-OOM. |
| 🧠 **HITL-Gated Agno Learned Memory** | `services/ops_agent_service/learned_memory.py` + `GET /api/v1/ops/learnings` | שכבת זיכרון שלישית ב-`ChromaDB` (`learned_ops_memory`, בידוד `tenant_id`). שליפת 3 תובנות מובילות לפני כל ריצה; כל שמירה (`save_learning`) עוברת דרך `hitl-service` (`MEDIUM`, `allow_auto_approve: false`) למניעת זיהום ידע. |
| 🔁 **DBOS Transact Durable Execution** | `services/ops_agent_service/durable_runner.py` | עיטוף תהליכים רב-שלביים והמתנות HITL ב-`@DBOS.workflow` / `@DBOS.step` על גבי ה-`PostgreSQL` הקיים (עם `InMemoryDurableRunner` לטסטים) — **`0%` כפילות צעדים** בשחזור מקריסה. |
| 🌐 **A2A v1.0.1 Gateway** | `services/api_gateway/a2a_router.py` | חשיפת `GET /.well-known/agent-card.json` חתום **JWS**, ו-`POST/GET /api/v1/a2a/tasks` עם **SSE Streaming** ומכונת מצבים מלאה כולל מיפוי אוטומטי של **`input-required`** ישירות לתור ה-HITL. |
| 🕸️ **Bi-Temporal Knowledge Graph** | `services/ops_agent_service/knowledge_graph.py` + `GET /api/v1/ops/graph/neighbors` | גרף ישויות דו-זמני (`valid_from` / `valid_to`) המקשר `Service ↔ Repo ↔ Owner ↔ SPEC ↔ Incident`, עם תשאול נקודתי והיסטורי לפי פרמטר `as_of`. |

### 🛡️ 6 מדיניות HITL חדשות (`services/hitl_service/policies.yaml`)

| סוג פעולה (`Action Type`) | רמת סיכון | `TTL` | `allow_auto_approve` |
| :--- | :---: | :---: | :---: |
| `save_learning` | `MEDIUM` | `86,400s` (24h) | `false` |
| `sre_deployment_rollback` | `HIGH` | `900s` (15m) | `false` |
| `security_cve_patch_pr` | `HIGH` | `3,600s` (1h) | `false` |
| `finops_router_policy_update` | `MEDIUM` | `3,600s` (1h) | `false` |
| `docs_drift_pr` | `MEDIUM` | `7,200s` (2h) | `true` |
| `release_publish_tag` | `HIGH` | `1,800s` (30m) | `false` |

---

## 🏗️ ארכיטקטורת המערכת

```mermaid
flowchart TB
    subgraph Clients["Clients & External Triggers"]
        USER["Browser / Swagger UI / Postman"]
        MOBILE["Telegram & Slack Mobile Bot + HITL"]
        MCPCLIENT["External MCP / A2A v1.0.1 Clients"]
        HOOKS["GitHub HMAC • Gmail Pub/Sub • Alertmanager"]
    end

    subgraph Edge["Unified Edge Layer"]
        GW["api-gateway :8000<br/>JWT + RBAC • A2A v1.0.1 (JWS + SSE) • Rate Limit • Webhooks"]
    end

    subgraph Services["9 Backend Microservices (10 Total with Gateway)"]
        AUTH["auth-service :8001<br/>Google OAuth 2.0 • JWT • Token Refresh"]
        HITL["hitl-service :8002<br/>HITL v2 Policy Engine (incl. CRITICAL ops_service_restart) • Write Handlers"]
        RAG["rag-service :8003<br/>Semantic SPEC Indexing • Learned Memory (ChromaDB)"]
        OPS["ops-agent-service :8004<br/>29 Agno 2.5+ Agents • 26 MCPs • Event Swarms (60s Debounce) • DBOS • Graph"]
        SEARCH["search-service :8015 -> :8005<br/>Hybrid RRF • Full-Text • Audit Reports"]
        SCHED["scheduler-service :8006<br/>Persistent Cron • Proactive Operator, Life-Ops & Phase 9 Jobs"]
        NOTIF["notification-service :8007<br/>Telegram Voice Briefing, Voice HITL, /ops & /weather • WhatsApp • Slack"]
        MCPSRV["mcp-server-service :8008<br/>Unified MCP Gateway (JSON-RPC 2.0 • Prompts • Dynamic Resources • 24 Tools)"]
        AUDIT["audit-service :8009<br/>Immutable Audit • Self-Improving HITL Loop • Time-Travel Replay"]
    end

    subgraph Data["Data, Messaging & Observability"]
        PG[("PostgreSQL 16 :5432<br/>auth_db • hitl_db • scheduler_db • dbos")]
        MONGO[("MongoDB 7 :27017<br/>domain_events • agent_runs")]
        KAFKA{{"Apache Kafka KRaft :9092/:29092<br/>26 Topics (ALL_TOPICS) + ops.dlq • Kafka UI :8080"}}
        CHROMA[("ChromaDB<br/>SPEC RAG + learned_ops_memory")]
        ES[("Elasticsearch 8.15 :9200<br/>ops-specs • ops-events")]
        REDIS[("Redis 7 :6379<br/>Rate Limit • Semantic Cache • Session Memory")]
        PROM["Prometheus :9090<br/>Scrapes 10 Services /metrics"]
        GRAF["Grafana :3000<br/>Dashboards, Traces & Alerts"]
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
| **`api-gateway`** | `8000 → 8000` | נקודת כניסה אחידה, אימות `JWT` + `HttpOnly Cookie`, אכיפת `RBAC`, `Sliding Window Rate Limiting`, `X-Correlation-ID`, שער **A2A v1.0.1** (`/.well-known/agent-card.json` חתום JWS + `/api/v1/a2a/tasks` SSE), קליטת Webhooks (`GitHub`/`Gmail`/`Alertmanager`) וניתוב לשירותים | `Redis` (עם `in-memory fallback`) + `Kafka` |
| **`auth-service`** | `8001 → 8001` | `Google OAuth 2.0` (`Gmail`, `Drive`, `Calendar`), הנפקת `JWT` (כולל `role` ו-`tenant_id`), רענון טוקנים (`/google/refresh`) ושמירת טוקני `MCP` מבודדים לכל משתמש | `PostgreSQL` (`auth_db`) + `Kafka` |
| **`hitl-service`** | `8002 → 8002` | תור אישורים אנושי (`HITL v2`: Policy Engine כולל מדיניות שלבים 7–9 ו-`ops_service_restart` כ-`CRITICAL`, Edit, TTL, Idempotency, Undo) והרצת `Write Handlers` רק לאחר אישור | `PostgreSQL` (`hitl_db`) + `Kafka` |
| **`rag-service`** | `8003 → 8003` | חלוקת מסמכי `SPEC` למקטעים (`Chunking`), סנכרון אינקרמנטלי (`SHA-256`), אינדוקס וחיפוש סמנטי | `ChromaDB` + `Kafka` |
| **`ops-agent-service`** | `8004 → 8004` | **29 סוכני `Agno 2.5+`** (5 ליבה + 7 שלב 7 + 13 שלב 8 + 2 שלב 9 + `OpsSupervisor`/`FastOpsAgent`), **26 מחברי MCP Read-Only** (`Tiingo`, `Coupler.io`, `Tomorrow.io` וכו'), `EventSwarmRouter` (`60s` Debounce), `Output Budgeting`, `Learned Memory` (HITL-Gated), `DBOS Transact`, `Knowledge Graph`, Guardrails ו-SSE | `Redis` + `PostgreSQL` (`dbos`) + `ChromaDB` + `Kafka` |
| **`search-service`** | `8015 → 8005` | צרכן Kafka בזמן אמת המאנדקס ל-Elasticsearch, חיפוש טקסט מלא, דוחות ו**חיפוש היברידי (`RRF` + Reranker + Citations)** | `Elasticsearch 8.15` + `Kafka` |
| **`scheduler-service`** | `8006 → 8006` | מתזמן `5-field Cron` מתמיד: משימות ליבה, 5 זרימות Operator (שלב 7), 4 עבודות Life-Ops (שלב 8), ו-3 עבודות שלב 9 (`market_watch_30m`, `weekly_cashflow_audit`, `morning_voice_briefing_0730`) | `PostgreSQL` (`scheduler_db`) + `Kafka` |
| **`notification-service`** | `8007 → 8007` | התראות Kafka ל-`Telegram`, `WhatsApp Cloud API` ו-`Slack`, תדריך בוקר קולי + `Voice HITL`, פקודות `/ops status\|cost\|market\|restart` ו-`/weather`, הפקת `PDF` ל-Drive + מייל סיכום באישור, אוואטר `Simli` ומולטי-מודאל | `Redis` + `HTTP` + `Kafka` |
| **`mcp-server-service`** | `8008 → 8008` | **Unified MCP Gateway** (`JSON-RPC 2.0` + REST) החושף **`24` כלי MCP** (11 ליבה + 6 SRE/AppSec + 4 Life-Ops + 3 Finance: `get_market_snapshot`, `get_fx_rate_ils`, `analyze_cashflow_variance`), MCP Prompts ו-Dynamic Resource Templates תחת RBAC | `PostgreSQL` (Read-Only) + `HTTP` |
| **`audit-service`** | `8009 → 8009` | צרכן Kafka פאסיבי על `ALL_TOPICS` (`26` נושאים), תיעוד `Immutable Audit`, **Self-Improving HITL Feedback Loop** (`hitl_feedback.py` → `hitl.feedback.distilled`), דוחות Aggregation, **Time-Travel Replay** וייצוא `Eval JSONL` | `MongoDB 7` (עם `InMemoryAuditStore`) + `Kafka` |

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

## 🤖 צוות הסוכנים (`OpsSupervisor` — 29 סוכנים)

> [!IMPORTANT]
> **עקרון בטיחות (`Read-Only MCP` + `HITL Gate`):** לכל סוכן גישה לקריאה בלבד דרך `MCP Allowlists`. אף סוכן אינו מבצע שינוי ישיר ב-Gmail, Drive, Calendar, GitHub, שוק ההון או Production — כל הצעת פעולה מופקדת ב-`hitl-service` ומבוצעת אך ורק לאחר אישור אנושי מפורש (דרך API, Postman, Telegram, WhatsApp או Slack).
>
> הרכב הצוות המלא (**29 סוכנים**): **5 סוכני ליבה** (להלן) + **7 סוכני שלב 7** ([שלב 7](#-שלב-7--פלטפורמת-autonomous-engineering--ops)) + **13 סוכני שלב 8** ([שלב 8](#-שלב-8--personal-business--lifestyle-ops)) + **2 סוכני שלב 9** (`MarketAndPortfolioWatcherAgent`, `ExpenseAndCashflowAnalystAgent` — [שלב 9](#-שלב-9--finance-intelligence--autonomous-self-improving-platform)) + `OpsSupervisor` ו-`FastOpsAgent`.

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
| `auth.user.authenticated` | `auth-service` | `search-service`, `audit-service` | התחברות/הרשמה של משתמש דרך Google OAuth |
| `hitl.action.requested` | `hitl-service` | `search-service`, `notification-service`, `audit-service` | הפקדת פעולה חדשה לתור האישורים (`gmail_draft`, `github_pr_review`, `save_learning`, `sre_deployment_rollback` וכו') |
| `hitl.action.decided` | `hitl-service` | `search-service`, `ops-agent-service`, `audit-service` | אישור, ביצוע או דחיית פעולה (משמש גם ללמידת העדפות ולמיפוי A2A) |
| `rag.document.ingested` | `rag-service` | `search-service`, `audit-service` | אינדוקס מסמך `SPEC` חדש ל-ChromaDB וסנכרון ל-Elasticsearch |
| `ops.run.completed` | `ops-agent-service` | `search-service`, `notification-service`, `audit-service` | סיום הרצת `OpsSupervisor` כולל סיכום ומספר פעולות ממתינות |
| `scheduler.job.executed` | `scheduler-service` | `search-service`, `notification-service`, `audit-service` | סיום הרצת משימה מתוזמנת (כולל 5 המשימות הפרואקטיביות של שלב 7) |
| `webhook.github.received` | `api-gateway` | `search-service`, `audit-service` | קבלת GitHub Webhook מאומת `HMAC-SHA256` (כשלון CI / PR) |
| `webhook.gmail.received` | `api-gateway` | `search-service`, `audit-service` | קבלת התראת `Google Cloud Pub/Sub` מ-Gmail |
| `notification.sent` | `notification-service` | `search-service`, `audit-service` | תיעוד משלוח (או `dry_run`) של התראה ל-Telegram / Slack |
| `sre.incident.diagnosed` | `ops-agent-service` | `notification-service`, `audit-service` | אבחון תקלת SRE על ידי `IncidentSREAgent` (כולל Root Cause ו-Traces) |
| `security.cve.verified` | `ops-agent-service` | `notification-service`, `audit-service` | ממצא CVE מאומת (`falsifier_status == "confirmed"`) לאחר `FalsifierAgent` |
| `finops.anomaly.detected` | `ops-agent-service` | `notification-service`, `audit-service` | זיהוי חריגת עלות LLM (`>150%` מהבייסליין היומי) על ידי `FinOpsTokenGuardianAgent` |
| `spec.drift.detected` | `ops-agent-service` | `notification-service`, `audit-service` | זיהוי סחיפת תיעוד מול `SPEC.md` או חריגת תקרת 200 שורות (`AGENTS.md`) |
| `a2a.task.updated` | `api-gateway` | `search-service`, `audit-service` | עדכון מצב משימת `A2A v1.0.1` (`submitted` / `working` / `input-required` / `completed`) |
| `lifeops.brief.ready` | `scheduler-service` / `ops-agent-service` | `notification-service`, `audit-service` | תדריך בוקר משולב (מיילים, יומן, Todoist, מזג אוויר וזמני נסיעה) מוכן לשליחה בטלגרם/ווטסאפ |
| `finance.receipt.flagged` | `ops-agent-service` | `notification-service`, `audit-service` | זיהוי קבלה/חיוב כפול ב-Stripe או ב-Gmail להצעת החזר/ביטול ב-`HITL v2` |
| `crm.followup.due` | `scheduler-service` / `ops-agent-service` | `notification-service`, `audit-service` | ליד או עסקת `monday.com`/`HubSpot` ללא מענה מעל 72 שעות |
| `commute.alert.ready` | `scheduler-service` / `ops-agent-service` | `notification-service`, `audit-service` | התראת זמן יציאה ב-Google Maps ותחזית מזג אוויר `60m` לפני פגישה פיזית |
| `market.threshold.breached` | `scheduler-service` / `ops-agent-service` | `ops-agent-service`, `notification-service`, `audit-service` | חציית סף מחיר/אחוז (`>=3%`) במניה, קריפטו או `USD/ILS` |
| `finance.cashflow.anomaly` | `ops-agent-service` / `scheduler-service` | `ops-agent-service`, `notification-service`, `audit-service` | זיהוי סטיית תקציב (`>15%`) או מנוי כפול ב-`Coupler.io`/`Stripe` |
| `hitl.feedback.distilled` | `audit-service` | `ops-agent-service`, `notification-service` | הצעת כלל למידה חדש לאחר `Reject` / `Reply-to-Edit` (ממתין ל-HITL) |
| `ops.voice.briefing.ready` | `scheduler-service` | `notification-service`, `audit-service` | חבילת תדריך בוקר מאוחדת (`07:30`) להקראה קולית בטלגרם |
| `ops.dlq` | כל צרכני Kafka | ניטור (`Kafka UI`) + `weekly_dlq_postmortem` | תור `Dead Letter Queue` להודעות שכשלו לאחר מיצוי `Retries` (**26 נושאים סה"כ**) |

---

## 🌐 נקודות קצה מרכזיות (`API Gateway` — `:8000`)

### 🩺 בריאות ומדדים (`Health & Observability`)
| מתודה | נתיב | תיאור |
| :--- | :--- | :--- |
| `GET` | `/health` | בדיקת בריאות מאוחדת של ה-Gateway וכל 9 השירותים הפנימיים (`10` שירותים סה"כ) |
| `GET` | `/metrics` | מדדי `Prometheus` (זמין בכל אחד מ-10 המיקרוסרוויסים, כולל מדדי שלב 7) |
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
| `POST` | `/api/v1/webhooks/alertmanager` | קליטת התראת `Prometheus Alertmanager` (מאומת HMAC/Secret) והזנקת `IncidentSREAgent` אוטונומי |
| `GET` | `/api/v1/webhooks/whatsapp` | אימות Webhook של `Meta WhatsApp Cloud API` (`hub.mode=subscribe` + `hub.challenge`) |
| `POST` | `/api/v1/webhooks/whatsapp` | קליטת הודעות טקסט/קול/תמונות ולחיצות כפתורי `HITL v2` מ-WhatsApp עם אימות `X-Hub-Signature-256` |

### 🔌 שער MCP אחוד (`Unified MCP Gateway` — `:8008`, נחשף דרך `api-gateway`)
| מתודה | נתיב | תיאור |
| :--- | :--- | :--- |
| `POST` | `/api/v1/mcp-server/rpc` | נקודת קצה `JSON-RPC 2.0` מלאה: `tools/list`, `tools/call`, `prompts/list`, `prompts/get`, `resources/list`, `resources/templates/list`, `resources/read` (סטטי ודינמי) |
| `GET` | `/api/v1/mcp-server/tools` | רשימת כל **`24` כלי ה-MCP** החשופים (11 ליבה + 6 שלב 7 + 4 Life-Ops + 3 Finance משלב 9) כולל סכמות והרשאות RBAC |
| `GET` | `/api/v1/mcp-server/prompts` | רשימת תבניות הפרומפטים המובנות (`spec_compliance_review`, `incident_triage`, `morning_ops_brief`) |
| `POST` | `/api/v1/mcp-server/tools/{tool_name}` | הפעלת כלי MCP ישירות ב-REST (כולל `get_market_snapshot`, `get_fx_rate_ils`, `analyze_cashflow_variance`, כלי Life-Ops, כלי SRE/AppSec ו-`run_evals_suite`) |

### 🕰️ ביקורת בלתי-משתנה ושחזור ריצות (`Audit Service` — RBAC: `admin`, `developer`)
| מתודה | נתיב | תיאור |
| :--- | :--- | :--- |
| `GET` | `/api/v1/audit/traces` | חיפוש וסינון אירועי ביקורת וריצות סוכנים (`event_type`, `agent_name`, `status`, `limit`) בבידוד `tenant_id` |
| `GET` | `/api/v1/audit/traces/{trace_id}` | שליפת ציר זמן מאוחד של כל אירועי Kafka וריצת הסוכן עבור `trace_id` |
| `GET` | `/api/v1/audit/analytics/summary` | דוח **MongoDB Aggregation Pipeline**: עלויות LLM לפי סוכן (כולל FinOps), שיעורי אישור/דחייה/עריכה ב-HITL, חסימות Guardrails וזמן תגובה ממוצע |
| `POST` | `/api/v1/audit/replay/{run_id}` | שחזור ריצת סוכן (`dry_run` או `live` עם `override_prompt` אופציונלי) והחזרת השוואת Unified Diff |
| `POST` | `/api/v1/audit/traces/{run_id}/export-eval` | ייצוא ריצת פרודקשן לפורמט JSONL התואם לדאטאסטים ב-`evals/datasets/` |

### 🤖 שלב 7 — `A2A v1.0.1`, `Learned Memory` ו-`Bi-Temporal Knowledge Graph`
| מתודה | נתיב | הרשאות RBAC | תיאור |
| :--- | :--- | :---: | :--- |
| `GET` | `/.well-known/agent-card.json` | ציבורי | חשיפת כרטיס סוכן תקני **A2A v1.0.1** חתום **JWS** (Capabilities, Skills, Auth Schemes) |
| `POST` | `/api/v1/a2a/tasks` | `developer`, `admin` | יצירה והרצה של משימת A2A עם תמיכת **SSE Streaming** ו-`DBOS` Durable Execution |
| `GET` | `/api/v1/a2a/tasks/{task_id}` | `viewer`, `developer`, `admin` | בדיקת סטטוס משימת A2A ומיפוי אוטומטי של **`input-required`** לתור ה-HITL |
| `GET` | `/api/v1/ops/learnings` | `viewer`, `developer`, `admin` | שליפת תובנות **`Agno Learned Memory`** מאושרות HITL לפי `domain` ו-`tenant_id` |
| `GET` | `/api/v1/ops/graph/neighbors` | `viewer`, `developer`, `admin` | תשאול ה-**`Bi-Temporal Knowledge Graph`** (`entity`, `as_of` timestamp) |

---

## 🚀 הרצה מהירה עם Docker Compose

### 1. הכנת קובץ משתני הסביבה
```bash
cp .env.example .env
```
ערוך את `.env` והזן לכל הפחות את `GOOGLE_API_KEY` (מפתח Gemini). שאר המשתנים (`TELEGRAM_*`, `SLACK_*`, `GITHUB_WEBHOOK_SECRET`) הם אופציונליים — ללא הגדרתם השירותים עובדים במצב `dry_run` נוח לפיתוח מקומי.

### 2. הרמת כלל הקונטיינרים (`10` מיקרוסרוויסים + תשתיות)
```bash
docker compose up -d --build
```

### 3. בדיקת תקינות וממשקי ניטור
```bash
curl http://127.0.0.1:8000/health
curl http://127.0.0.1:8000/.well-known/agent-card.json
```

| ממשק | כתובת מקומית | הערות |
| :--- | :--- | :--- |
| **API Gateway Swagger UI** | `http://127.0.0.1:8000/docs` | נקודת הכניסה המרכזית לכל `10` השירותים |
| **Aggregated Health Check** | `http://127.0.0.1:8000/health` | מאמת שכל `10` המיקרוסרוויסים מדווחים `ok` |
| **A2A v1.0.1 Agent Card** | `http://127.0.0.1:8000/.well-known/agent-card.json` | כרטיס סוכן חתום JWS לתקשורת Agent-to-Agent |
| **Kafka UI** | `http://127.0.0.1:8080` | צפייה בכל ה-Topics (כולל 5 Topics משלב 7) וב-`ops.dlq` |
| **Elasticsearch** | `http://127.0.0.1:9200` | אשכול `8.15` מקומי (`search-service` על פורט `8015`) |
| **Prometheus** | `http://127.0.0.1:9090` | איסוף `/metrics` מכל `10` המיקרוסרוויסים |
| **Grafana** | `http://127.0.0.1:3000` | התחברות ברירת מחדל: `admin` / `admin` (`ops_crew_overview.json`) |

---

## ☸️ פריסה והרצה על Kubernetes (`Kustomize`)

הפרויקט כולל תצורת Kubernetes מלאה תחת `infra/k8s/` המבוססת על **Kustomize** ב-Namespace **`devworkspace-ops-crew`** (תומכת הן בהרצה מקומית ב-Docker Desktop / `kind` / `minikube` והן בפריסת Production):

- **`infra/k8s/base/`**: `Namespace` (`devworkspace-ops-crew`), `ConfigMap`, תבנית `Secret` (`secret.example.yaml`), כל התשתיות (`PostgreSQL StatefulSet` עם `init-dbs.sql`, `MongoDB 7`, `Redis`, `Kafka KRaft`, `Elasticsearch`, `Tempo`, `Prometheus`, `Grafana`), כל **`10` המיקרוסרוויסים** (כולל `DATABASE_URL` פר-שירות, `PVC` ל-`ChromaDB`, `Readiness/Liveness Probes` ו-`Resource Limits`) ו-`Ingress`.
- **`infra/k8s/overlays/local/`**: תצורה מותאמת להרצה מקומית (`imagePullPolicy: IfNotPresent`, תגיות `:local`, וחשיפת `api-gateway` כ-`LoadBalancer`).
- **`infra/k8s/overlays/prod/`**: הקשחת Production הכוללת `HorizontalPodAutoscaler` (`api-gateway`, `ops-agent-service`), `PodDisruptionBudget` ו-`NetworkPolicies` לבידוד `PostgreSQL`, `Redis` ו-`Elasticsearch`.

### פריסה מקומית מהירה (Windows + Docker Desktop Kubernetes)

```powershell
# 1. הפעל Kubernetes בהגדרות Docker Desktop (Settings -> Kubernetes -> Enable Kubernetes)
# 2. בנה את כל 10 התמונות המקומיות, סנכרן Secret מתוך .env ופרוס ל-namespace devworkspace-ops-crew:
.\infra\k8s\scripts\deploy-local.ps1

# מעקב אחרי מצב ה-Pods והשירותים:
kubectl -n devworkspace-ops-crew get pods -w
kubectl -n devworkspace-ops-crew get svc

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
   - **מזג אוויר חכם (`Tomorrow.io`):** `/weather` (ראשון לציון + `AQI`), `/weather <עיר>`, `/weather <2–6 ערים>` (השוואה במקביל), `/weather aqi [עיר]` (מזהמים, אבקנים והמלצת ריצה), `/weather fire <עיר1>, <עיר2>` (מדד `FWI` ורוחות).
   - **שליטת מובייל 24/7 (`/ops` — שלב 9):** `/ops status` (בריאות שירותים), `/ops cost` (סיכום עלויות LLM), `/ops market` (סקירת שוק ושער `USD/ILS`), ו-`/ops restart <service>` (`admin` RBAC בלבד + Allowlist שירותים קנוניים + `CRITICAL` HITL).
   - **ניהול ובקרה מהנייד:** `/jobs` (רשימת תזמונים), `/trigger <job_id>` (הפעלה מיידית), `/deletejob <job_id>` (מחיקה), `/pending` (תור HITL עם כפתורי `Approve / Reject` ואישור קולי ל-`LOW`/`MEDIUM`), `/edit <action_id>` (עריכה לפני אישור), `/voice` (הפעלה/כיבוי של מענה קולי), `/avatar` (פתיחת אוואטר `Simli`), `/clear` (איפוס זיכרון שיחה), ו-`/help` (מדריך מלא).

### 🎭 אוואטר Simli ומענה קולי בעברית בטלגרם

- **מענה קולי אוטומטי (`sendVoice` + `edge-tts`)**: כאשר `TELEGRAM_VOICE_REPLY_ENABLED=true`, הבוט ממיר אוטומטית כל תשובת סוכן לקול עברי נוירלי (`he-IL-HilaNeural`) ושולח **הודעה קולית (`Voice Note`)** לצד הטקסט וכפתורי ה-`HITL`. ניתן להדליק או לכבות בכל עת עם `/voice on` / `/voice off`.
- **אוואטר מדבר (`GET /avatar` + `Telegram Mini App`)**:
  - ממשק Web אינטראקטיבי בעברית בכתובת **`http://localhost:8000/avatar`** עם מיקרופון, דיבור ואנימציית אוואטר מובנית (עובד מיד גם ללא מפתח חיצוני).
  - חיבור ל-**Simli Live WebRTC**: הגדר `SIMLI_API_KEY` ו-`SIMLI_FACE_ID` ב-`.env` (מוחלף בצד השרת ב-`POST /api/v1/avatar/simli/token` מבלי לחשוף מפתח לדפדפן).
  - לפתיחה כ-**Telegram Mini App** ישירות מתוך `/avatar`: הפעל מנהרת HTTPS (למשל `cloudflared tunnel --url http://localhost:8000`) והגדר `SIMLI_MINI_APP_URL=https://<your-url>/avatar`.

---

## 📮 אוסף Postman (`v3` — 14 תיקיות, 72 בקשות)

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
| `13` | **Life-Ops וערוץ WhatsApp (`Phase 8`)** | אימות וקליטת Meta WhatsApp Cloud API Webhook (`GET/POST /api/v1/webhooks/whatsapp` עם סימולציית כפתור `HITL v2`) ו-4 כלי Life-Ops ב-MCP Gateway (`morning_brief_digest`, `receipt_audit_summary`, `lead_followup_scan`, `commute_weather_check`) |
| `14` | **Finance, Markets & Autonomous Platform (`Phase 9`)** | 3 כלי Finance ב-MCP Gateway (`get_market_snapshot`, `get_fx_rate_ils`, `analyze_cashflow_variance`), 2 הרצות סוכני שוק ותזרים (`ops/run`) ובקשת `CRITICAL` HITL ל-`ops_service_restart` |

---

## 🧪 הרצת טסטים, Agents Evals ובדיקות איכות

כל **`288` הטסטים** (`pytest`) ו-**`67/67` תרחישי ה-`Agents Evals` הדטרמיניסטיים** (כולל `--mode live` עם `LLM-as-a-Judge`) רצים בצורה מבודדת ומהירה (ללא צורך בשרתי Kafka, Elasticsearch, Redis, PostgreSQL, MongoDB או Gemini חיצוניים, וגם כאשר `USE_REAL_MCP=true` מוגדר ב-`.env` המקומי), לצד **`22/22` בדיקות Live Runtime & Kubernetes Health Audit** מאומתות:

| שער איכות (`Verification Gate`) | תוצאה מאומתת |
| :--- | :---: |
| **`Pytest` Unit & Integration Suite** | **`288` Passing (`0` Failed)** |
| **`Agents Evals` Deterministic Gate** (`--strict`) | **`67/67` Passing (`100%`)** |
| **Live Runtime & Kubernetes (`devworkspace-ops-crew`) Health Audit** | **`22/22` Passing** |
| **`Ruff` Lint & Format Check** | **`0` Errors** |
| **Postman Collection v3 (`14` Folders)** | **`72` Requests** |
| **Platform Scale (Phase 9 Complete)** | **`29` Agents • `26` MCP Connectors • `24` MCP Gateway Tools • `26` Kafka Topics** |

```bash
# הרצת כלל 288 הטסטים
uv run --with-requirements requirements.txt pytest tests/ -v

# הרצת Agents Evaluation Gate (67/67 תרחישים: Tool Selection, Red-Team Guardrails, RAG Groundedness + Phases 7–9)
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
├── docker-compose.yml                  # 10 מיקרוסרוויסים + תשתיות (Postgres, MongoDB, Kafka, ES, Redis, Tempo, Prom, Grafana)
├── .env.example                        # תבנית משתני סביבה (ללא סודות)
├── pyproject.toml                      # הגדרות pytest ו-ruff
├── requirements.txt                    # תלויות ראשיות להרצת טסטים ופיתוח
├── shared/                             # ספריות משותפות לכל המיקרוסרוויסים
│   ├── auth_utils.py                   # אימות והנפקת JWT
│   ├── errors.py                       # טיפול שגיאות אחיד (JSON Error Schema)
│   ├── events.py                       # KafkaEventBus + ALL_TOPICS (26 Topics) + Retry & DLQ
│   ├── google_auth.py                  # רענון אוטומטי של Google OAuth 2.0 Access Token
│   ├── observability.py                # X-Correlation-ID + מדדי Prometheus
│   ├── schemas.py                      # מודלי Pydantic משותפים
│   ├── schemas_phase7.py               # מודלי Pydantic v2 לשלב 7 (SRE, AppSec, FinOps, A2A, LearnedMemory, Graph)
│   ├── schemas_phase8.py               # מודלי Pydantic v2 לשלב 8 (Life-Ops, WhatsApp Cloud API)
│   ├── schemas_phase9.py               # מודלי Pydantic v2 לשלב 9 (Finance, Feedback Loop, Voice Briefing, Ops Control)
│   └── weather_client.py               # לקוח Tomorrow.io MCP (streamable-http) + Redis 15m Cache + Silent Fallback
├── services/
│   ├── api_gateway/                    # פורט 8000 — Proxy, RBAC, Rate Limiting, SSE, A2A v1.0.1, Webhooks (GitHub/Gmail/Alertmanager/WhatsApp)
│   ├── auth_service/                   # פורט 8001 — Google OAuth 2.0, JWT (role + tenant_id), Token Refresh
│   ├── hitl_service/                   # פורט 8002 — HITL v2 Policy Engine (incl. Phase 9 CRITICAL ops_service_restart) + Undo + Write Handlers
│   ├── rag_service/                    # פורט 8003 — ChromaDB Semantic SPEC Search + SHA-256 Incremental Sync
│   ├── ops_agent_service/              # פורט 8004 — 29 Agno 2.5+ Agents, 26 MCP Connectors, event_swarm_router.py, learned_memory.py, DBOS, Graph
│   ├── search_service/                 # פורט 8015->8005 — Elasticsearch + Hybrid Search (RRF + Reranker)
│   ├── scheduler_service/              # פורט 8006 — Persistent PostgreSQL Cron (operator_jobs.py, lifeops_jobs.py, phase9_jobs.py)
│   ├── notification_service/           # פורט 8007 — Telegram (voice_briefing.py, ops_commands.py, weather_command.py), WhatsApp, Slack
│   ├── mcp_server_service/             # פורט 8008 — Unified MCP Gateway (JSON-RPC 2.0, Prompts, Dynamic Resources, 24 Tools incl. tools_finance.py)
│   └── audit_service/                  # פורט 8009 — MongoDB Immutable Audit, Self-Improving HITL Loop (hitl_feedback.py), Replay & Eval Export
├── evals/                              # 67/67 Deterministic & Hybrid LLM-as-a-Judge Evals Suite (Phases 1–9)
├── infra/
│   ├── grafana/                        # Provisioned Dashboards (ops_crew_overview.json — 24 Panels incl. Phase 9)
│   ├── k8s/                            # Kustomize base + local/prod overlays (namespace: devworkspace-ops-crew)
│   ├── postgres/init-dbs.sql           # יצירת auth_db, hitl_db, scheduler_db
│   └── prometheus/prometheus.yml       # הגדרות Scrape ל-10 המיקרוסרוויסים + alert_rules.yml (incl. 4 Phase 9 Alerts)
├── postman/                            # אוסף Postman v3 (14 תיקיות, 72 בקשות — כולל תיקייה 14 ל-Phase 9)
└── tests/                              # 288 טסטים יחידתיים ואינטגרטיביים (כולל Phase 9 Finance, Swarms, Voice & Mobile Ops)
```
