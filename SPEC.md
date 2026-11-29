# SPEC — מפרט טכני וארכיטקטורה (`devworkspace-ops-crew`)

## 1. מבנה תיקיות וקבצים חדשים/מעודכנים

```text
devworkspace-ops-crew/
├── AGENTS.md                                      # הנחיות גלובליות לסוכני פיתוח (Spec-First, Rules, CLI)
├── PRD.md | SPEC.md | PLAN.md | STATE.md          # מסמכי תכנון ומעקב מצב (Spec-Driven)
├── services/
│   ├── mcp_server_service/                        # [NEW] Custom MCP Server (Streamable HTTP / JSON-RPC)
│   │   ├── Dockerfile
│   │   ├── requirements.txt
│   │   ├── config.py                              # הגדרות Transport, Auth ו-URLs פנימיים
│   │   ├── server.py                              # אתחול שרת MCP ורישום Tools + Resources
│   │   ├── tools_ops.py                           # חשיפת Hybrid Search, HITL, Scheduler ככלי MCP
│   │   └── tools_dev.py                           # כלי Dev Lifecycle: GitHub, Jira, Read-Only DB, Pytest
│   └── ops_agent_service/
│       ├── guardrails.py                          # [NEW] Input/Output/Tool Guardrails Engine
│       ├── context_manager.py                     # [NEW] Context Budgeting, Pruning & Anti-Poisoning
│       ├── telemetry.py                           # [NEW] Token & Cost Accounting + Prometheus Counters
│       ├── mcp_connectors.py                      # [UPDATE] הרחבה לחיבור Jira / GitHub / DB / Custom MCP
│       └── agents.py                              # [UPDATE] הזרקת Guardrails + ContextManager ל-Pipeline
├── evals/                                         # [NEW] Agents Evaluation Suite
│   ├── datasets/
│   │   ├── tool_selection.jsonl                   # תרחישי בחירת כלים (OpsSupervisor & FastOpsAgent)
│   │   ├── guardrails_redteam.jsonl               # תרחישי Prompt Injection, PII ופעולות אסורות
│   │   └── rag_groundedness.jsonl                 # תרחישי דיוק שליפה מול SPEC/ES
│   ├── runner.py                                  # מנוע הרצת Evals (Deterministic + LLM-as-a-Judge)
│   ├── scorers.py                                 # פונקציות ניקוד (Tool Match, Latency, Cost, Faithfulness)
│   └── report.py                                  # הפקת דוח JSON/Markdown ו-Gate ל-CI
├── infra/
│   └── k8s/                                       # [NEW] Kubernetes Manifests (Kustomize)
│       ├── base/                                  # Namespace, ConfigMap, Secret template, Stateful infra (PG/Redis/Kafka/ES/Prom/Grafana), 9 Services + Ingress
│       ├── overlays/
│       │   ├── local/                             # Docker Desktop / kind / minikube (imagePullPolicy: IfNotPresent, LoadBalancer)
│       │   └── prod/                              # HPA, PodDisruptionBudget, NetworkPolicies
│       └── scripts/
│           └── deploy-local.ps1                   # סקריפט בנייה ופריסה מקומית בלחיצה אחת
└── .github/workflows/
    ├── ci.yml                                     # [UPDATE] הוספת שלב Evals Gate ובדיקת 200-line ceiling
    └── cd.yml                                     # [NEW] בניית Docker Images ופריסה/אימות K8s
```

## 2. Custom MCP Server (`services/mcp_server_service`)
- **פרוטוקול ותעבורה:** MCP סטנדרטי מעל Streamable HTTP / JSON-RPC 2.0 (לחיבור מרוחק מתוך Docker/K8s ולקוחות כמו Cursor/Claude Code), מאובטח ב-Bearer Token / JWT דרך `shared/auth_utils.py`.
- **Tools נחשפים:**
  - `search_workspace_hybrid(query, top_k)` — פונה ל-`search_service` (Hybrid RRF מעל Elasticsearch + ChromaDB).
  - `enqueue_hitl_action(action_type, payload, reason)` — פונה ל-`hitl_service` ויוצר בקשת אישור ל-Slack/Telegram.
  - `manage_scheduled_job(operation, cron, task_prompt)` — פונה ל-`scheduler_service`.
  - `jira_query_or_create(action, jql, issue_payload)` — חיבור Jira REST API (קריאה ישירה; יצירה/שינוי עוברים דרך HITL).
  - `db_readonly_query(sql)` — מריץ אך ורק שאילתות `SELECT` מאומתות מול PostgreSQL/SQLite עם `LIMIT` כפוי ו-Timeout של 3 שניות.
  - `run_targeted_tests(test_path)` — מריץ pytest מוגבל לתיקיית `tests/` במצב Read-Only ומחזיר תקציר כשלים.
- **Resources נחשפים:**
  - `workspace://specs/list`
  - `workspace://hitl/pending`
  - `workspace://metrics/summary`

## 3. שכבת Guardrails (`services/ops_agent_service/guardrails.py`)
צינור אימות בן 3 שלבים העוטף כל קריאה לסוכן:
1. **Pre-LLM Input Guard:** זיהוי Prompt Injection / Jailbreak, מיסוך PII וסודות, והגבלת אורך קלט.
2. **Pre-Tool Policy Guard:** מטריצת הרשאות לפי סוכן (`OpsSupervisor` / `FastOpsAgent`), ניתוב כפוי ל-`hitl-service` בפעולות משנות-מצב, ואימות פרמטרים ב-Pydantic v2.
3. **Post-LLM Output Guard:** מניעת דליפת System Prompt, מפתחות סביבה ו-PII בפלט.

## 4. Context Engineering & Telemetry (`context_manager.py`, `telemetry.py`)
- **תקצוב חלון הקשר (Token Budget Allocator):** 15% System + Guardrails, 20% Memory + Learned Preferences, 40% RAG/ES Snippets, 25% Tool Outputs + Response.
- **מניעת Context Distraction / Poisoning / Clash:** סינון לפי Relevance Threshold, דה-דופליקציה לפי Hash/מסמך עם עדיפות לגרסה עדכנית, ודחיסת היסטוריה ארוכה ל-Rolling Summary.
- **מעקב טוקנים ועלויות (`telemetry.py`):** מדדי `agent_tokens_total`, `agent_cost_usd_total`, `guardrail_blocks_total`, `mcp_tool_latency_seconds` ב-Prometheus ו-Circuit Breaker (`MAX_AGENT_STEPS`, תקרת טוקנים/עלות).

## 5. Agents Evaluation (`evals/`)
- **Deterministic Evals (CI בכל PR):** 30 תרחישים (10 Tool Selection, 10 Guardrails Red-Team, 10 RAG Groundedness).
- **CI Gate:** כישלון אוטומטי אם `guardrail_block_rate < 1.0`, `tool_selection_accuracy < 0.90`, או `rag_groundedness < 0.85`.

## 6. Kubernetes, CD וניקוי `app/`
- **Kubernetes (`infra/k8s/`):** ארכיטקטורת Kustomize מלאה עם `base/` (כל 9 המיקרוסרוויסים כולל `DATABASE_URL` פר-שירות ו-PVC ל-ChromaDB, וכל התשתיות: PostgreSQL StatefulSet עם `init-dbs.sql`, Redis, Kafka KRaft, Elasticsearch, Prometheus, Grafana ו-Ingress) + `overlays/local/` (להרצה מקומית עם `deploy-local.ps1`) + `overlays/prod/` (כולל HPA, PodDisruptionBudget ו-NetworkPolicies).
- **CD (`.github/workflows/cd.yml`):** בניית Docker Images לכל 9 השירותים ואימות מניפסטים של Kubernetes.
