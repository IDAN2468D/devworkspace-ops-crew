# PRD — שלב 7: Autonomous Engineering & Ops Platform (`devworkspace-ops-crew`)

- **ענף יעד:** `feat/phase7-autonomous-ops-platform`
- **תאריך יצירה:** `2026-12-03`
- **בסיס ארכיטקטוני:** המשך ישיר לשלב 6 (10 מיקרוסרוויסים, `Unified MCP Gateway`, `HITL v2`, `MongoDB 7` Audit & Replay, `Prometheus` + `Grafana` + `Tempo`, `K8s Kustomize`, `30/30 Evals`).

## 1. מטרת העדכון (Vision & Executive Summary)

לאחר השלמת שלבים 0–6, מערכת `DevWorkspace Ops Crew` מנהלת אוטומציות Workspace (Gmail, Drive, Calendar, GitHub, Code Review ו-CI Healing) במודל מגיב (Reactive). מטרת **שלב 7** היא להפוך את הפלטפורמה ל-**Autonomous Engineering & Ops Platform** ברמת פרודקשן של 2026 באמצעות שלושה צירים מקבילים:

1. **הרחבת צוות הסוכנים ל-6 מומחים חדשים:** SRE וחוקר תקלות 24/7 (`IncidentSREAgent`), צמד אבטחה ואימות חולשות (`AppSecTriageAgent` + `FalsifierAgent`), שומר עלויות AI ותשתיות (`FinOpsTokenGuardianAgent`), מונע סחיפת תיעוד (`SpecDriftAndDocsAgent`), קפטן שחרור גרסאות (`ReleaseCaptainAgent`), ומודיעין פגישות חוצה-מערכות (`MeetingIntelAgent`).
2. **משימות אוטונומיות ומתוזמנות (Proactive Workflows):** מעבר מהפעלה ידנית לסריקות רקע 24/7 (Operator Mode), תדריכי טרום-פגישה, ניתוח שבועי של `ops.dlq` והפקת תרחישי `evals`, ואימות אוטומטי לאחר Deployment.
3. **שדרוגי פלטפורמה ותשתית סוכנים:** למידה מצטברת מוגנת-HITL (`Agno Learned Memory`), חשיפת פרוטוקול `A2A v1.0.1` לצד `MCP`, עמידות לנפילות (`DBOS Transact` על ה-PostgreSQL הקיים), שדרוג למודי צוות מתקדמים ב-Agno 2.5+ (`route` / `tasks`) עם `Tool Output Budgeting`, וזיכרון גרפי דו-זמני (`Bi-Temporal Knowledge Graph`).

## 2. השראה וביסוס מחקרי (2026 Benchmarks)

- **AI SRE & 24/7 Operator Mode:** מבוסס על ארכיטקטורת [HolmesGPT (CNCF Sandbox)](https://github.com/robusta-dev/holmesgpt) (Operator Mode, Deployment Verification ו-Tool Output Budgeting), [IncidentFox](https://www.incidentfox.ai/blog/best-open-source-ai-sre-tools.html) (קורלציה תלת-שכבתית ומיפוי תלויות מ-Traces) ו-[OpenAI SRE Sev Bot](https://developers.openai.com/cookbook/examples/agents_api/apps/sev_bot/readme).
- **Agentic Security & Falsification:** מבוסס על שרשרת 5 השלבים של [Rival Security](https://rival.security/guides/agentic-vulnerability-management) (Reachability-based CVE triage) ועקרון ה-Falsification Pass של [Clear-Capabilities/agentic-security](https://github.com/Clear-Capabilities/agentic-security).
- **FinOps for AI:** מבוסס על [AI Agents for FinOps 2026](https://assistents.ai/blogs/ai-agents-for-finops-usecases) (מעבר מ-Inform ל-Operate עם תקציבים ו-HITL).
- **Agno Learned Memory & Workflows 2.5+:** מבוסס על [Agno — Memory: How Agents Learn](https://www.agno.com/blog/memory) ועדכוני [Agno Community Roundups (2026)](https://www.agno.com/blog/community-roundup-february-2026).
- **A2A Protocol & Durable Execution:** מבוסס על [A2A vs MCP on the Wire (v1.0.1)](https://safeguard.sh/resources/blog/a2a-vs-mcp-how-the-agent2agent-protocol-works-on-the-wire), [Zylos Durable Execution Research](https://zylos.ai/research/2026-04-24-durable-execution-agent-runtimes/) ו-[NiteAgent DBOS Transact Analysis](https://niteagent.com/blog/durable-execution-agents-2026/).
- **Knowledge Graph, Docs Drift & Meeting Intel:** מבוסס על [Mnemoverse Memory Comparison (2026)](https://mnemoverse.com/docs/library/ai-memory-solutions-2026-q3), [DevOps Documentation Drift](https://www.devopsschool.com/blog/top-10-ai-tools-to-automate-repetitive-documents-for-devops-teams/), [Release Management 2026](https://mtfinstitute.com/insights/release-management-2026-pipeline-controls-incident-learning/) ו-[Spinach AI / Meeting BaaS MCP](https://www.spinach.ai/blog/top-meeting-ai-mcp-servers).

## 3. דרישות פונקציונליות — סוכנים חדשים (Phase 7 Agents)

| מזהה | סוכן | תפקיד ודרישה פונקציונלית | רמת HITL | עדיפות |
| :--- | :--- | :--- | :---: | :---: |
| **FR-7.1** | **`IncidentSREAgent`** | חקירה אוטונומית של התראות `Alertmanager`/Prometheus, שאילתות `Tempo` Traces, בדיקת `Kafka (ops.dlq)` והצלבה מול Commits אחרונים ב-GitHub וריצות עבר ב-`audit_service`. הפקת Root Cause והצעת Rollback או Issue. | `HIGH` (Rollback) / `MEDIUM` (Issue) | P0 |
| **FR-7.2** | **`AppSecTriageAgent` + `FalsifierAgent`** | סריקת `requirements.txt`, `uv.lock` וקובצי `Dockerfile` מול פיד OSV/GitHub Advisories, דירוג לפי חשיפה אמיתית (`Reachability` מול `ingress.yaml`), הרצת **Falsification Pass** להפרכת False Positives, והפקדת PR תיקון. | `MEDIUM` / `HIGH` (PR) | P0 |
| **FR-7.3** | **`FinOpsTokenGuardianAgent`** | ניטור עלויות LLM, צריכת טוקנים ו-Cache Hit Rate מתוך `audit_service` (MongoDB Aggregation) ו-`Prometheus`. זיהוי חריגות לפי `tenant_id` וסוכן, והצעת עדכון מדיניות ב-`model_router.py` או התראה. | `MEDIUM` (Policy Update) | P1 |
| **FR-7.4** | **`SpecDriftAndDocsAgent`** | בדיקה אוטומטית בכל מיזוג PR של חריגות בין קוד חדש לבין `SPEC.md`, אוסף ה-Postman ותקרת 200 השורות (`AGENTS.md`). הפקת PR עדכון תיעוד ואינדוקס מחדש ב-`rag_service`. | `MEDIUM` (Docs PR) | P1 |
| **FR-7.5** | **`ReleaseCaptainAgent`** | איסוף ראיות לשחרור גרסה (הרצת `run_evals_suite` ו-`run_targeted_tests`, בדיקת אפס `HIGH` HITL פתוחים ו-DLQ נקי), הפקת Release Notes + PDF ל-Drive, ובדיקת Post-Deploy Canary למשך 10 דקות. | `HIGH` (Release Tag) | P1 |
| **FR-7.6** | **`MeetingIntelAgent`** | קליטת תמלולי פגישות או הקלטות קוליות (על גבי `multimodal.py`), חילוץ החלטות ו-Action Items חוצי-פגישות, והפקדת חבילת פעולות (GitHub Issues + Calendar Follow-up + טיוטת מייל) ב-`hitl-service`. | `LOW`–`MEDIUM` | P2 |

## 4. דרישות פונקציונליות — משימות אוטונומיות ושדרוגי פלטפורמה

| מזהה | מודול / יכולת | דרישה פונקציונלית | עדיפות |
| :--- | :--- | :--- | :---: |
| **FR-7.7** | **Proactive Operator & Scheduled Workflows** | 5 משימות מתוזמנות/מבוססות-אירוע ב-`scheduler_service` ו-`Kafka`: סריקת בריאות 24/7 (`15m`), תדריך טרום-פגישה (`30m` לפני אירוע), ניתוח DLQ + Postmortem שבועי + ייצוא ל-`evals/`, סריקת CVE יומית, ו-Post-Deploy Verification. | P0 |
| **FR-7.8** | **Agno Learned Memory (HITL-Gated)** | הוספת שכבת זיכרון שלישית (`Learned Memory`) ב-`ChromaDB` לשמירת תובנות תפעוליות ו-Runbooks שנלמדו מתקלות. כל קריאה ל-`save_learning` עוברת דרך `hitl-service` (`MEDIUM`) למניעת זיהום ידע. | P0 |
| **FR-7.9** | **Agno 2.5+ Team Modes & Output Budgeting** | שדרוג `OpsSupervisor` לתמיכה דינמית במצב `route` (ניתוב ישיר חוסך RPM) ומצב `tasks` (פירוק משימות משותף), ומימוש `Tool Output Budgeting` שמקצץ ומסכם פלטים ארוכים (לוגים/Diffים) לפני הכניסה ל-LLM. | P0 |
| **FR-7.10** | **Durable Execution (`DBOS Transact`)** | עיטוף ריצות מרובות-שלבים והמתנות HITL ב-`ops_agent_service` עם `DBOS Transact` על גבי ה-`PostgreSQL` הקיים (`@DBOS.workflow`, `@DBOS.step`), לשחזור מלא מקריסות ללא שכפול פעולות כתיבה. | P0 |
| **FR-7.11** | **A2A Protocol v1.0.1 Gateway** | חשיפת `GET /.well-known/agent-card.json` (חתום JWS) ו-Endpoints לניהול משימות A2A (`submitted`, `working`, `input-required` הממופה ל-HITL, `completed`, `failed`) עם SSE Streaming ב-`api_gateway`. | P1 |
| **FR-7.12** | **Bi-Temporal Knowledge Graph** | הוספת שכבת גרף ישויות דו-זמנית (`valid_from` / `valid_to`) המקשרת `Service ↔ Repo ↔ Owner ↔ SPEC ↔ Incident`, נגישה ככלי חיפוש ב-`mcp-server-service` וב-`ops-agent-service`. | P2 |

## 5. דרישות לא-פונקציונליות ויעדי הצלחה (NFRs & KPIs)

- **תקרת מודולריות (`AGENTS.md`):** כל קובץ Python חדש תחת `services/`, `shared/` ו-`evals/` חייב להישאר **עד 200 שורות קוד**; אין להוסיף פיצ'רים לתיקיית `app/` המורשת.
- **חיסכון ב-RPM ו-Latency:** מעבר ל-`mode="route"` בבקשות חד-סוכניות + `Tool Output Budgeting` יצמצם קריאות Gemini ב-`30%–50%` ויקצץ פלט כלי מעל `4,000` תווים באופן דטרמיניסטי.
- **עמידות לנפילות (Crash Recovery):** `0%` פעולות כפולות (מייל/PR/Issue) בעת הפעלה מחדש של `ops-agent-service` באמצע ריצה, מאומת בבדיקת Fault Injection.
- **דיוק אבטחה (Zero Alert Fatigue):** ה-`FalsifierAgent` מחויב לצרף הוכחת Reachability לכל ממצא `CRITICAL`/`HIGH`; סריקה שנכשלה חלקית לעולם לא תדווח כ-"ירוקה".
- **תאימות לאחור מלאה:** כל 146 הטסטים הקיימים, 30 תרחישי ה-`Evals` הדטרמיניסטיים ו-11 תיקיות ה-Postman הקיימות עוברים `100%` ללא שבירה (עם `in-memory fallback` לכל אינטגרציה חיצונית חדשה).

## 6. מחוץ להיקף (Out of Scope)

- הרמת קלאסטר `Temporal` נפרד (נשתמש ב-`DBOS Transact` על גבי ה-`PostgreSQL` הקיים).
- ביצוע אוטומטי של פעולות הרסניות בפרודקשן (`Rollback`, `Release Tag`, `PR Merge`) ללא אישור `HITL` מפורש.
- בניית Frontend Web מלא (ניתן לצרוך את `A2A` ו-`SSE` מכל לקוח או מ-Telegram/Slack).
