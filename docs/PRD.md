# PRD — שדרוג לפלטפורמת Enterprise AI (שלב 5 — `devworkspace-ops-crew`)

## מטרת העדכון

הפיכת `devworkspace-ops-crew` ממערכת מיקרוסרוויסים מבוססת סוכנים (9 שירותים, Guardrails, Custom MCP, Evals ו-Kubernetes) לפלטפורמת **Enterprise AI Platform** מלאה בזמן אמת — עם תגובות `SSE Streaming`, תמיכה במולטי-מודאל (`Voice` ו-`Screenshots`) בטלגרם, שרידות מודלים (`Semantic Cache` + `Model Fallback`), מנוע מדיניות `HITL v2`, אבחון אוטומטי לכשלי CI (`Self-Healing`), תצפיתיות מבוזרת (`OpenTelemetry` + דשבורדים מוכנים ל-Grafana), והפרדת הרשאות (`RBAC` + `Multi-Tenant`).

## קהל יעד ומשתמשים

- **מפתח / ראש צוות (Primary User):** מפעיל משימות Ops ו-Dev Lifecycle בטקסט, בקול או בצילום מסך מ-Telegram/API, מקבל עדכוני ביניים חיים, ועורך/מאשר פעולות רגישות לפני ביצוע.
- **צוותי פיתוח (Multi-Tenant Teams):** עובדים במקביל בסביבה מבודדת לפי `tenant_id` והרשאות `RBAC` (`admin`, `developer`, `viewer`).
- **סוכני AI ולקוחות MCP חיצוניים:** צורכים חיפוש משודרג עם Reranking וציטוטים מדויקים דרך `mcp-server-service`.
- **מראיינים ומגייסים טכניים:** בוחנים יכולות Production מתקדמות — Distributed Tracing, LLM-as-a-Judge Evals, Policy-as-Code ו-Event-Driven Auto-Remediation.

## דרישות פונקציונליות (Functional Requirements — Phase 5)

| **מזהה** | **מודול** | **דרישה פונקציונלית** | **עדיפות** |
| --- | --- | --- | --- |
| **FR-08** | **SSE Streaming & Live Telegram Progress** | חשיפת `POST /api/v1/ops/run/stream` (`text/event-stream`) המשדר אירועי ביניים בזמן אמת (`agent_selected`, `tool_call`, `guardrail_check`, `hitl_enqueued`, `final_answer`), ועדכון הודעה חי בטלגרם (`editMessageText`) | P0 |
| **FR-09** | **Semantic Cache & Model Fallback** | שכבת Cache סמנטי ב-`Redis` לשאילתות חוזרות (עם TTL ו-Similarity Threshold) + ניתוב גיבוי אוטומטי (`Model Fallback`) במקרה של `429 Rate Limit` או Timeout עם Exponential Backoff | P0 |
| **FR-10** | **HITL v2 (Policy, Edit, TTL, Undo)** | מנוע מדיניות סיכון דינמי (`LOW`/`MEDIUM`/`HIGH` מ-YAML/DB), עריכת Payload לפני אישור (`PATCH /api/v1/hitl/{action_id}`), פקיעה אוטומטית (`TTL`), מניעת כפילויות (`Idempotency-Key`) ופעולות פיצוי (`POST /api/v1/hitl/{action_id}/undo`) | P0 |
| **FR-11** | **OpenTelemetry Tracing & Grafana Dashboards** | אינסטרומנטציה מלאה של `OpenTelemetry` בכל 9 המיקרוסרוויסים (ייצוא ל-`Tempo`/`Jaeger`), כולל `Spans` לקריאות LLM ו-MCP, לצד Provisioning אוטומטי של דשבורדי JSON וכללי Alerting ב-`infra/grafana/` | P0 |
| **FR-12** | **Telegram Multimodal (Voice & Screenshots)** | קליטת הודעות קוליות (`voice`) בטלגרם לתמלול ישיר והרצת `FastOpsAgent`, וקליטת צילומי מסך (`photo`) של שגיאות/לוגים לאבחון אוטומטי והפקדת `github_issue` דרך `hitl-service` | P1 |
| **FR-13** | **Event-Driven CI Self-Healing** | צרכן Kafka ייעודי על `webhook.github.received` המזהה כשלון CI, שולף לוג כשל + `PR Diff` + מסמכי `SPEC`, ומפיק תקציר שורש תקלה (`Root Cause`) והצעת תיקון לטלגרם עם כפתור פתיחת Issue/Review | P1 |
| **FR-14** | **RAG v2 (Reranking, Incremental Sync, Citations)** | הוספת שכבת Reranking אחרי `RRF` ב-`search-service`, סנכרון אינקרמנטלי מבוסס `SHA-256` (אינדוקס מחדש רק למסמכים שהשתנו), והחזרת ציטוטים מדויקים (שם מסמך, מקטע וציון) בפלט הסוכן | P1 |
| **FR-15** | **Hybrid Evals (`LLM-as-a-Judge`) & Regression** | הרחבת `evals/` למצב `--mode live` עם `LLM-as-a-Judge` (Faithfulness, Relevance, Tool Accuracy), שמירת היסטוריית ציונים והשוואת Regression בין גרסאות פרומפט ב-Nightly CI | P1 |
| **FR-16** | **Multi-Tenant & RBAC** | הוספת תפקידים ב-JWT (`admin`, `developer`, `viewer`), אכיפת הרשאות ב-`api-gateway` וב-`mcp-server-service`, ובידוד נתונים לפי `tenant_id` ב-`hitl_db`, `scheduler_db` ו-`ChromaDB` | P2 |

## דרישות לא-פונקציונליות (NFRs) ויעדי הצלחה (KPIs)

- **תקרת מודולריות (200-Line Ceiling):** כל קובץ Python חדש שנוסף בשלב 5 חייב להישאר עד **200 שורות קוד**, ללא פגיעה בתיקיית `app/` המורשת.
- **זמן לתחילת תגובה (TTFB ב-Streaming):** מתחת ל-`400ms` עד לשידור האירוע הראשון (`agent_selected`) ב-`POST /api/v1/ops/run/stream`.
- **חיסכון בצריכת מודלים (Cache Hit Rate):** ירידה של לפחות `30%` בקריאות LLM חוזרות בשאילתות `SPEC`/RAG עם זמן תגובה מתחת ל-`120ms` ב-Cache Hit.
- **בטיחות ואידמפוטנטיות ב-HITL:** `0%` ביצוע כפול על בקשות עם אותו `Idempotency-Key`, ואכיפה של `100%` ממדיניות הסיכון `HIGH` (חסימת Auto-Approve אוטומטית).
- **תצפיתיות מקצה לקצה:** `100%` מהבקשות ב-`api-gateway` נושאות `traceparent` (`W3C Trace Context`) משורשר עד `Kafka` ו-`hitl-service`.
- **תאימות לאחור מלאה:** כל 105 הטסטים הקיימים ב-`tests/`, 30 תרחישי ה-`Evals` הדטרמיניסטיים ו-10 תיקיות ה-Postman ממשיכים לעבור `100%` ללא שבירת חוזי API.

## מחוץ להיקף (Out of Scope)

- בניית ממשק Web מלא (Frontend React/Next.js) — ניתן יהיה להוסיף Ops Control Plane עתידי בשלב 6 מעל ה-`SSE` וה-API הקיים.
- החלפת תשתית `PostgreSQL` / `Kafka` / `Elasticsearch` / `ChromaDB` הקיימת.
- תוספת פיצ'רים לתיקיית `app/` המונוליתית המורשת.

---

# PRD — שלב 6: Audit & Time-Travel Replay (`audit-service` + MongoDB)

## מטרת העדכון (Phase 6)

לאחר השלמת שלב 5 (9 מיקרוסרוויסים, Kafka, HITL v2, Guardrails, RAG v2, OTel ו-Multi-Tenant RBAC), מטרת שלב 6 היא להוסיף למערכת `DevWorkspace Ops Crew` שכבת **Audit בלתי-משתנה (Immutable Black Box)** ושחזור ריצות (**Time-Travel Replay**) המבוססת על **MongoDB 7** ומיקרוסרוויס #10 (`audit-service`).

השירות פותר שני צרכים מרכזיים:
1. **תצפיתיות וביקורת מלאה (Full Agent Lineage):** שמירת כל מסלול הריצה של סוכן ה-AI במסמך דוקומנטרי אחד (קלט מסונן, החלטות Guardrails, הקשר מ-`ContextManager`, קריאות כלים, החלטות ועריכות HITL, עלות וסטטוס) ללא הוספת השהיה למסלול הקריטי.
2. **שחזור ריצות וזיהוי רגרסיות (Time-Travel Replay & Analytics):** הרצה חוזרת של ריצת עבר במצב `dry_run` או חי מול פרומפט/מודל עדכני, והפקת דוחות אנליטיים מבוססי MongoDB Aggregation Pipelines.

## קהל יעד ומשתמשים (Phase 6)

- **מנהל מערכת / צוות אבטחה (`admin`):** צופה בתיעוד מלא של כל אירועי המערכת לפי `tenant_id`, מנתח דוחות עלויות, שגיאות ושיעורי אישור/דחייה ב-HITL, ומבצע Replay לתחקור תקלות.
- **מפתח AI / Backend (`developer`):** משחזר ריצות סוכנים שנכשלו או הפיקו פלט לא מדויק במצב `dry_run` כדי לבדוק שיפורי פרומפט/מודל, ומייצא מקרי קצה ישירות אל `evals/datasets/`.

## דרישות פונקציונליות (Functional Requirements — Phase 6)

| מזהה | מודול / יכולת | דרישה פונקציונלית | עדיפות |
| :--- | :--- | :--- | :---: |
| **FR-21.1** | **Immutable Kafka Audit Consumer** | מיקרוסרוויס `audit-service` (פורט `8009`) המאזין כצרכן פאסיבי לכלל ה-Topics ב-Kafka (`ALL_TOPICS` מתוך `shared/events.py`) ושומר כל אירוע ב-`MongoDB` תחת אוסף `domain_events` עם `trace_id`, `tenant_id` ו-`timestamp`. | P0 |
| **FR-21.2** | **Agent Run Lineage Store** | איחוד ושמירת תיעוד ריצות סוכנים באוסף `agent_runs` (פרומפט מסונן, `session_id`, כלים שנבחרו, החלטות Guardrails, פעולות HITL שנוצרו/נערכו, עלות `$` וסטטוס סופי). | P0 |
| **FR-21.3** | **Trace Query & Filtering API** | חשיפת `GET /api/v1/audit/traces` ו-`GET /api/v1/audit/traces/{trace_id}` דרך `api-gateway` לסינון לפי `tenant_id`, `event_type`, `agent_name`, סטטוס וטווח תאריכים (עם אכיפת RBAC ובידוד `tenant_id`). | P0 |
| **FR-21.4** | **MongoDB Aggregation Analytics** | חשיפת `GET /api/v1/audit/analytics/summary` המריץ MongoDB Aggregation Pipelines (`$match`, `$group`, `$sort`) ומחזיר: עלות LLM לפי סוכן, אחוז אישור/דחייה/עריכה ב-HITL, כמות חסימות Guardrails וזמן תגובה ממוצע. | P1 |
| **FR-21.5** | **Time-Travel Replay** | חשיפת `POST /api/v1/audit/replay/{run_id}` השולף את ה-Snapshot ההיסטורי של הריצה ומריץ אותו מחדש מול `ops-agent-service` במצב `dry_run` (ברירת מחדל) או חי, ומחזיר השוואת Diff בין הפלט המקורי לפלט החדש. | P1 |
| **FR-21.6** | **Eval Dataset Export** | חשיפת `POST /api/v1/audit/traces/{run_id}/export-eval` הממיר ריצת פרודקשן לאובייקט JSONL התואם לפורמט `evals/datasets/` לצורך מניעת רגרסיות עתידיות. | P2 |

## דרישות לא-פונקציונליות ויעדי הצלחה (Phase 6 NFRs & KPIs)

- **תקרת מודולריות (`AGENTS.md`):** כל קובץ Python חדש תחת `services/audit_service/` חייב להישאר **עד 200 שורות קוד**, ללא שום שינוי בתיקיית `app/` המורשת וללא שבירת הטסטים הקיימים.
- **אפס השהיה במסלול הקריטי (Zero Critical-Path Latency):** כתיבת ה-Audit מתבצעת אסינכרונית דרך Kafka בלבד (`ops-agent-service` ו-`hitl-service` אינם ממתינים ל-MongoDB).
- **עקביות ביקורת (Audit Completeness):** 100% מאירועי `ALL_TOPICS` נשמרים ב-MongoDB תוך פחות מ-`2s` עם אינדקסים על `(tenant_id, timestamp)` ו-`trace_id`.
- **תמיכה בבדיקות ללא תשתית (In-Memory Fallback):** ל-`mongo_store.py` קיים `in-memory fallback` מלא (`InMemoryAuditStore`) כך שכל בדיקות `pytest` ירוצו מהר וללא תלות בקונטיינר MongoDB חי.
- **אבטחה ובידוד (Multi-Tenant RBAC):** גישה ל-`/api/v1/audit/*` מותרת לתפקידי `admin` ו-`developer` בלבד (`viewer` נחסם ב-`403`), וכל שאילתה מסוננת קשיח לפי `tenant_id` מה-JWT.

---

# PRD — שלב 5.5: Unified MCP Gateway & Protocol Upgrade (`mcp-server-service` + `ops-agent-service`)

## מטרת העדכון (Phase 5.5 — MCP Consolidation)

הפיכת `mcp-server-service` (פורט `8008`) ל-**Unified MCP Gateway** — שכבת כלים, משאבים ופרומפטים אחודה, מאובטחת ומנוטרת (JSON-RPC 2.0 + REST) המשרתת הן את סוכני ה-Agno הפנימיים (`OpsSupervisor` ו-`FastOpsAgent`) והן לקוחות IDE חיצוניים (Cursor / Claude Code).

## דרישות פונקציונליות (Functional Requirements — Phase 5.5)

| מזהה | מודול / יכולת | דרישה פונקציונלית | עדיפות |
| :--- | :--- | :--- | :---: |
| **FR-5.5.1** | **Unified MCP Client ב-`ops-agent-service`** | חיבור `ops-agent-service` ל-`mcp-server-service` דרך `custom_mcp_url` עם הזרקת `X-Tenant-ID`, `X-Correlation-ID` ו-`traceparent`, ומנגנון Fallback בטוח לבדיקות (`USE_UNIFIED_MCP_GATEWAY=false`). | P0 |
| **FR-5.5.2** | **MCP Prompts (`prompts/list`, `prompts/get`)** | חשיפת 3 תבניות עבודה מובנות לשימוש חוזר: `spec_compliance_review`, `incident_triage` ו-`morning_ops_brief`, כולל נקודת קצה REST משלימה (`/api/v1/mcp-server/prompts`). | P0 |
| **FR-5.5.3** | **Dynamic Resource Templates** | חשיפת `resources/templates/list` וקריאה דינמית (`resources/read`) עבור `workspace://specs/{doc_id}`, `workspace://hitl/{action_id}` ו-`workspace://events/topic/{topic}` בכפוף ל-RBAC (`check_mcp_resource_permission`). | P0 |
| **FR-5.5.4** | **5 כלי MCP חדשים** | הוספת `invoke_ops_crew` (עם הגנת רקורסיה `X-MCP-Origin`), `hitl_manage_action` (`approve`/`reject`/`edit`/`undo` — `undo` ל-`admin` בלבד), `search_dlq_events`, `index_spec_document` ו-`run_evals_suite`. | P0 |

## דרישות לא-פונקציונליות (Phase 5.5 NFRs)

- **ממשל קוד (`AGENTS.md`):** כל מודול Python חדש או מפוצל יישמר מתחת לתקרה של **200 שורות**.
- **אבטחה ו-RBAC:** אכיפת `shared/rbac.py` ברמת כל כלי ומשאב (`viewer` מוגבל לכלי קריאה בלבד; `undo` מוגבל ל-`admin` בלבד; מניעת לולאות רקורסיביות באמצעות `X-MCP-Origin: mcp-server-service`).
- **Observability:** מדידת `mcp_tool_latency_seconds` עם תווית `caller="ops-agent|external"`, `mcp_resource_reads_total{template, status}` ו-`mcp_prompt_requests_total{prompt_name, status}` + פאנלים ייעודיים ב-Grafana (`ops_crew_overview.json`).
- **תאימות לאחור:** שמירה מלאה על 6 הכלים הקיימים ונקודות הקצה REST (`/api/v1/mcp-server/*`).

---

# PRD — v2.0 Delta (`devworkspace-ops-crew` v2.0)

## מטרת העדכון (v2.0 Delta)

הידוק חוויית המשתמש, אמינות התפעול ואיכות הסוכנים בפרודקשן מעל 10 המיקרוסרוויסים הקיימים — באמצעות שקיפות לפני אישור ב-HITL, מניעת הצפת התראות, סטרימינג קולי/אווטאר מיידי ברמת משפט ושער איכות אוטומטי ב-CI.

## דרישות v2.0 Delta

| מזהה | תחום | דרישה פונקציונלית ו-UX | מדד הצלחה (KPI) |
| :--- | :--- | :--- | :--- |
| **FR-2.0.1** | **HITL UX Upgrade (`dry_run_preview` + TTL)** | כל בקשת אישור ב-`hitl-service` כוללת `dry_run_preview` מובנה (נמענים וגוף מייל, בדיקת התנגשות ביומן, או Diff קצר ל-GitHub) המוצג ישירות בכרטיסי Telegram/Slack, לצד פקיעה אוטומטית (`ttl_seconds: 1800` → `EXPIRED`), רמת סיכון `CRITICAL`, מפתח אידמפוטנטיות ייחודי (`idempotency_key`) ואימות מוכנות Rollback (`verify_rollback_ready`). | `0%` ביצוע כפול; `100%` הצגת Dry-Run לפני אישור ופקיעה אוטומטית של בקשות שפג תוקפן. |
| **FR-2.0.2** | **Alert Debouncing (60s Redis Window)** | איגוד התראות זהות/דומות (כגון כשלי CI חוזרים באותו Repository) בחלון זמן של `60s` באמצעות `Redis` (עם `in-memory fallback`) ושליחת הודעה מאוחדת אחת בערוצי Telegram/Slack. | צמצום התראות כפולות בחלון `60s` להודעה מאוחדת אחת (`100%` איגוד ללא אובדן אירועים). |
| **FR-2.0.3** | **Sentence-Level Voice & Simli Avatar SSE Streaming** | פירוק זרם ה-SSE של הסוכן ברמת משפט (`event: sentence` ב-`sse_proxy.py` דרך `X-Voice-Stream` / `sentence_stream`) והזרמה מיידית למנוע TTS (`voice_reply.py`) ולאווטאר Simli (`simli_avatar.py`) מיד עם סיום המשפט הראשון, ללא המתנה לסיום התשובה המלאה. | תחילת ניגון אודיו/אווטאר מיד לאחר המשפט הראשון במקום בסיום התגובה המלאה. |
| **FR-2.0.4** | **CI Evals Quality Gate (`MIN_PASS_RATE = 0.85`)** | הוספת Job קל משקל (`pr-smoke-evals`) ב-`.github/workflows/ci.yml` המריץ בכל PR סט Smoke Evals של 15 תרחישי ליבה (`rag_groundedness`, `tool_selection`, `guardrails_redteam`) וחוסם Merge אם ציון המעבר הכולל יורד מתחת ל-`0.85`. | חסימה אוטומטית של רגרסיות איכות בכל PR בעלות `$0` ובזמן ריצה קצר. |

---

# PRD — שלב 7: Autonomous Engineering & Ops Platform (`devworkspace-ops-crew`)

- **ענף יעד:** `feat/phase7-autonomous-ops-platform`
- **פירוט מלא:** ראה גם [PRD_PHASE7.md](PRD_PHASE7.md)

## מטרת העדכון (Phase 7)

הפיכת `DevWorkspace Ops Crew` מפלטפורמה מגיבה (Reactive) ל-**Autonomous Engineering & Ops Platform** הכוללת 7 סוכנים מומחים חדשים, 5 משימות פרואקטיביות 24/7, זיכרון למידה מוגן-HITL (`Agno Learned Memory`), תקצוב פלטי כלים (`Tool Output Budgeting`), מצבי צוות `Agno 2.5+` (`route` / `tasks`), הרצה עמידה לנפילות (`DBOS Transact`), שער פרוטוקול `A2A v1.0.1` וגרף ידע דו-זמני (`Bi-Temporal Knowledge Graph`).

## דרישות פונקציונליות (Phase 7 — FR-7.1 עד FR-7.12)

| מזהה | מודול / סוכן | דרישה פונקציונלית | עדיפות |
| :--- | :--- | :--- | :---: |
| **FR-7.1** | **`IncidentSREAgent`** | חקירה אוטונומית של התראות Alertmanager/Prometheus, שאילתות Tempo Traces ו-DLQ, הצלבת Commits והפקת `IncidentDiagnosis` עם Rollback/Issue דרך HITL (`sre_deployment_rollback`, `HIGH`). | P0 |
| **FR-7.2** | **`AppSecTriageAgent` + `FalsifierAgent`** | סריקת תלויות OSV, דירוג Reachability (`internet_unauth`→`unused_image`), הפרכת False Positives ("Evidence before severity" + "Never fake green"), ופרסום `security.cve.verified` רק במאומתים + PR דרך HITL (`security_cve_patch_pr`, `HIGH`). | P0 |
| **FR-7.3** | **`FinOpsTokenGuardianAgent`** | ניטור עלויות LLM ו-Cache Hit Rate, זיהוי חריגות >`150%` מהבייסליין (`finops.anomaly.detected`), והצעת `finops_router_policy_update` (`MEDIUM`) דרך HITL. | P1 |
| **FR-7.4** | **`SpecDriftAndDocsAgent`** | בדיקת סחיפת `SPEC.md`, אוסף Postman ותקרת 200 השורות (`AGENTS.md`), פרסום `spec.drift.detected` והצעת `docs_drift_pr` (`MEDIUM`). | P1 |
| **FR-7.5** | **`ReleaseCaptainAgent`** | שער שחרור גרסה (Evals + Tests + 0 HITL `HIGH` פתוחים + DLQ נקי), פרסום `release_publish_tag` (`HIGH`) ואימות Post-Deploy Canary. | P1 |
| **FR-7.6** | **`MeetingIntelAgent`** | חילוץ החלטות ו-Action Items מתמלולי פגישות והפקדת פעולות המשך דרך HITL. | P2 |
| **FR-7.7** | **5 Proactive Operator Workflows** | `operator_sweep_15m`, `pre_meeting_dossier`, `weekly_dlq_postmortem` (עם ייצוא ל-`evals/datasets/`), `daily_cve_sweep` ו-`post_deploy_canary`. | P0 |
| **FR-7.8** | **Agno Learned Memory (HITL-Gated)** | שכבת למידה ב-ChromaDB מבודדת `tenant_id`; כל שמירה עוברת דרך `save_learning` (`MEDIUM`) ב-`hitl-service`. | P0 |
| **FR-7.9** | **Agno 2.5+ (`route`/`tasks`) & Output Budgeting** | ניתוב דינמי למצב `route` או `tasks` + קיצוץ פלטי כלים >`4,000` תווים תוך שמירת שורות `ERROR`/`WARN`. | P0 |
| **FR-7.10** | **Durable Execution (`DBOS Transact`)** | עטיפת שלבים ב-PostgreSQL (`dbos` schema) + `InMemoryDurableRunner` עם `0%` כפילות צעדים בשחזור מקריסה. | P0 |
| **FR-7.11** | **A2A Protocol v1.0.1 Gateway** | חשיפת `GET /.well-known/agent-card.json` (חתום JWS), `POST/GET /api/v1/a2a/tasks`, SSE ומיפוי HITL ל-`input-required`. | P1 |
| **FR-7.12** | **Bi-Temporal Knowledge Graph** | גרף ישויות דו-זמני (`valid_from`/`valid_to`) המקשר `Service ↔ Repo ↔ Owner ↔ SPEC ↔ Incident` ב-`GET /api/v1/ops/graph/neighbors`. | P2 |

---

# PRD — שלב 8: Personal, Business & Lifestyle Ops Expansion (`devworkspace-ops-crew`)

- **ענף יעד:** `feat/phase8-personal-business-lifeops`
- **תאריך עדכון:** `2026-12-04`

## מטרת העדכון (Phase 8)

הרחבת `DevWorkspace Ops Crew` לצוות **Personal, Business & Lifestyle Ops** מלא — הכולל **18 חיבורי MCP חיצוניים חדשים** (Read-Only Allowlisted), **13 סוכנים ייעודיים חדשים** (**27 סוכנים סה"כ** בצוות `OpsSupervisor` במצב `route`), **ערוץ WhatsApp Cloud API דו-כיווני רשמי** (טקסט, קול, תמונות, כפתורי `HITL v2` ו-Message Templates מחוץ לחלון 24 השעות), **16 מדיניות HITL v2 חדשות** (`LOW`–`CRITICAL`), **4 עבודות Cron פרואקטיביות**, **4 כלי MCP Gateway חדשים** (**21 כלים סה"כ**), **55 תרחישי Evals** ו-**13 תיקיות Postman**.

## דרישות פונקציונליות (Phase 8 — FR-8.1 עד FR-8.18)

| מזהה | מודול / סוכן | מסלול | דרישה פונקציונלית | עדיפות |
| :--- | :--- | :--- | :--- | :---: |
| **FR-8.1** | **`ExecutiveChiefOfStaffAgent`** | אישי | מצליב `Gmail`, `Calendar`, `Todoist`, `monday.com`, `Slack`/`WhatsApp` ו-`Weather` להפקת תדריך בוקר/ערב (טקסט/קול), זיהוי התנגשויות ותעדוף (`LOW`). | P0 |
| **FR-8.2** | **`KnowledgeAndStudyCoachAgent`** | אישי | קולט קישורי `YouTube` (`YouTube Transcript MCP`) או PDF, מסכם לנקודות פעולה, שומר ב-`Notion`/`Obsidian` ומאנדקס ב-`rag-service` (`LOW`). | P0 |
| **FR-8.3** | **`TravelAndErrandsAgent`** | אישי | מחלץ אישורי טיסות, מלונות ותורים מ-`Gmail`, בונה לו"ז ב-`Calendar`, מצליב מידע ב-`Firecrawl` ומכין רשימות ב-`Todoist` (`LOW`–`MEDIUM`). | P1 |
| **FR-8.4** | **`FinanceAndInvoicesAgent`** | עסקי/אישי | אוסף קבלות מ-`Gmail` ומתמונות בטלגרם/ווטסאפ (`multimodal.py`), מצליב מול `Stripe MCP`, מאתר כפילויות ומציע החזרים/ביטולים (`CRITICAL`). | P0 |
| **FR-8.5** | **`CRMAndFollowUpAgent`** | עסקי | סורק `monday.com`, `Gmail` ו-`WhatsApp`/`Slack`, מזהה לידים/לקוחות ללא מענה, מכין טיוטת Follow-Up ומעדכן סטטוס (`MEDIUM`/`HIGH`). | P0 |
| **FR-8.6** | **`DeepResearchAndMarketAgent`** | עסקי/אישי | חוקר שוק, מתחרים והשוואת מחירים דרך `Firecrawl MCP`, משווה מול `Drive`/`Notion` ומפיק דוח מובנה עם מקורות (`LOW`). | P1 |
| **FR-8.7** | **`SmartHomeRoutineAgent`** | אישי | מתאם בין `Home Assistant MCP` ל-`Calendar`, טלגרם וווטסאפ: הפרדה קשיחה בין `ha_scene_safe` (`LOW`) ל-`ha_sensitive_action` מנעולים/אזעקה (`HIGH`). | P2 |
| **FR-8.8** | **`CreativeAndBrandStudioAgent`** | יצירתי/עסקי | מחובר ל-`Canva MCP` ו-`Google Drive`: עריכה וייצוא מצגות/פוסטים לפי Brand Kit ל-`PDF`/`PNG`/`PPTX` (`LOW`–`MEDIUM`). | P1 |
| **FR-8.9** | **`SalesAndPipelineAgent`** | עסקי | מחובר ל-`HubSpot MCP`, `Airtable MCP` ו-`Gmail`: איתור עסקאות ללא צעד הבא, הכנת תדריכי מכירה ויצירת משימות המשך (`MEDIUM`). | P1 |
| **FR-8.10** | **`WorkflowBridgeAgent`** | חוצה-אפליקציות | מחובר ל-`Zapier MCP` / `Make MCP`: הפעלת Zaps/Scenarios מאחורי שער `HITL v2` (`zapier_trigger_action`, `HIGH`, `allow_auto_approve: false`). | P1 |
| **FR-8.11** | **`LocalConciergeAndCommuteAgent`** | לייף-סטייל | מחובר ל-`Google Maps MCP`, `Weather MCP` ו-`Calendar`: חישוב זמני יציאה לפגישות פיזיות, המלצות והתראות מזג אוויר (Read-Only). | P1 |
| **FR-8.12** | **`VacationAndStayPlannerAgent`** | לייף-סטייל | מחובר ל-`Airbnb MCP`, `Google Maps MCP` ו-`Weather MCP`: השוואת דירות לפי תקציב, מרחק ומזג אוויר ושמירה ב-`Airtable`/`Notion` (`LOW`). | P2 |
| **FR-8.13** | **`FocusAndMoodEnvironmentAgent`** | לייף-סטייל | מחובר ל-`Spotify MCP`, `Home Assistant MCP` ו-`Calendar`: מצב "Deep Work" בפקודה אחת (`spotify_playback_control`, `LOW`). | P2 |
| **FR-8.14** | **WhatsApp Cloud API Channel** | תקשורת | ערוץ דו-כיווני ב-`notification-service` וב-`api-gateway`: אימות `hub.challenge` + `X-Hub-Signature-256`, מולטי-מודאל, כפתורי `HITL v2` ו-Templates מחוץ לחלון 24 שעות. | P0 |
| **FR-8.15** | **Life-Ops Scheduled Workflows** | אוטומציה | 4 עבודות Cron ב-`scheduler_service/lifeops_jobs.py`: תדריך בוקר (`08:00`), ביקורת קבלות שבועית, סריקת Follow-Up דו-שבועית ובדיקת ניווט (`60m` לפני פגישה). | P0 |
| **FR-8.16** | **Read-Only MCP Allowlists** | אבטחה | כלל 18 שרתי ה-MCP החדשים מוגבלים ל-`include_tools` לקריאה בלבד; כל כתיבה מנותבת ל-`hitl-service`. | P0 |
| **FR-8.17** | **Untrusted Data Guardrails** | אבטחה | כל פלט מ-`WhatsApp`, `Slack`, `Firecrawl` ו-`Zapier` נעטף ב-`<untrusted_data>` דרך `guardrails.py` ומוגבל ב-`output_budget.py` (`4,000` תווים). | P0 |
| **FR-8.18** | **Routing & RPM Control** | ביצועים | `OpsSupervisor` פועל במצב `route` כברירת מחדל ומנתב ל-1–2 סוכנים בלבד מתוך 27 הסוכנים ללא הגדלת RPM בבקשות שגרתיות. | P0 |
| **FR-8.19** | **Tomorrow.io MCP App (Phase 8.6)** | לייף-סטייל / תקשורת | שדרוג מחבר ה-Weather MCP ל-**Tomorrow.io MCP App** (`streamable-http` חינמי ללא API Key, 9 כלי `tio_mcp_apps_*` Read-Only: תחזית, השוואה לאתמול, השוואת 2–6 ערים, `AQI`, אבקנים, מזהמים ושריפות), מיקום ברירת מחדל ראשון לציון (`31.9730, 34.7925`), חיבור חי לתדריך הבוקר (`08:00`) ול-`tools_lifeops`, פקודת `/weather [עיר]` בטלגרם עם התראות פעולה בעברית, ו-Fallback אופליין מלא ל-`stdio`/`mock` ב-CI. | P0 |

---

# PRD — שלב 9: Finance Intelligence & Autonomous Self-Improving Platform (`devworkspace-ops-crew`)

- **ענף יעד:** `feat/phase9-finance-markets-autonomous-platform`
- **תאריך עדכון:** `2026-12-07`

## מטרת העדכון (Phase 9)

הפיכת `DevWorkspace Ops Crew` למערכת הפעלה פיננסית ותפעולית אוטונומית ולומדת 24/7 — הכוללת **29 סוכנים**, **26 מחברי MCP חיצוניים Read-Only** (בתוספת `Tiingo MCP` ו-`Coupler.io MCP`), **24 כלי `MCP Gateway`**, **26 נושאי Kafka**, **Self-Improving HITL Feedback Loop**, **Event-Driven Kafka Swarms** עם Debounce של `60s`, **Voice-First Daily Briefing & Voice HITL**, **24/7 Mobile Ops Control** (`/ops status|cost|market|restart`), **67 תרחישי Evals דטרמיניסטיים** ותיקייה **14** ב-Postman.

## דרישות פונקציונליות (Phase 9 — FR-9.1 עד FR-9.8)

| מזהה | מודול / סוכן | דרישה פונקציונלית | רמת HITL / אבטחה | עדיפות |
| :--- | :--- | :--- | :---: | :---: |
| **FR-9.1** | **`Tiingo MCP` (Read-Only)** | שליפת מחירי מניות, קריפטו, שערי מט"ח (`USD/ILS`, `EUR/ILS`) וחדשות פיננסיות עם Redis Cache (`300s` TTL) ו-In-Memory Fallback מלא. | Read-Only Allowlist | P0 |
| **FR-9.2** | **`Coupler.io MCP` (Read-Only)** | שאילתת דוחות פיננסיים מאוחדים מ-`Stripe`, חשבוניות והוצאות חודשיות לפי תקופה וקטגוריה. | Read-Only Allowlist | P0 |
| **FR-9.3** | **`MarketAndPortfolioWatcherAgent`** | ניטור Watchlist אישי ושערי מט"ח (`USD/ILS`), זיהוי חריגות (`>=3%` או חציית סף) והפקת התראת שוק ממוקדת. | `LOW` (`market_alert_rule_update`) | P0 |
| **FR-9.4** | **`ExpenseAndCashflowAnalystAgent`** | הצלבת הוצאות מ-`Coupler.io` + `Stripe` + קבלות `Gmail`, זיהוי מנויים כפולים וסטיית תקציב (`>15%`). | `MEDIUM` (`finance_budget_adjustment`) | P1 |
| **FR-9.5** | **Self-Improving HITL Feedback Loop** | האזנה ל-`hitl.action.decided`; על כל `rejected`/`edited`, סימון `eval_candidate=true` ב-MongoDB 7, הרצת Counterfactual Replay והצעת `LearnedInsight` חדשה ללא כתיבה אוטומטית. | `MEDIUM` (`save_learning` HITL-Gated) | P0 |
| **FR-9.6** | **Event-Driven Kafka Swarms** | נתב אירועים חי (`event_swarm_router.py`) המאזין ל-`webhook.gmail.received`, `webhook.github.received`, `market.threshold.breached` ו-`finance.cashflow.anomaly` עם `60s` Redis Debounce ועטיפת `<untrusted_data>`. | Read-Only + `HITL v2` | P0 |
| **FR-9.7** | **Voice-First Daily Briefing & Voice HITL** | תדריך בוקר קולי בעברית (`07:30` Asia/Jerusalem) ותמיכה באישור/דחייה קוליים של `HITL` (חסימת ביצוע ישיר ל-`HIGH`/`CRITICAL` ללא `action_id` וביטוי אישור מפורש). | `HIGH`/`CRITICAL` Blocked without `action_id` | P1 |
| **FR-9.8** | **24/7 Mobile Ops Control** | פקודות טלגרם `/ops status`, `/ops cost`, `/ops market` ו-`/ops restart <service>` עם אימות `admin` RBAC, Allowlist שירותים קנוניים ו-`ops_service_restart` כ-`CRITICAL` HITL (`allow_auto_approve=false`, `ttl_seconds=600`). | `admin` RBAC + `CRITICAL` HITL | P1 |

---

# PRD — שלב 10: Enterprise Hardening, Verified Autonomy & Intelligence Upgrade (`devworkspace-ops-crew`)

- **ענף יעד:** `feat/phase10-hardening-verified-autonomy`
- **תאריך עדכון:** `2026-12-10`

## מטרת העדכון (Phase 10)

הפיכת `DevWorkspace Ops Crew` למערכת **מאומתת, חסינה, חכמה ונקייה מחוב טכני** (`0` קבצים מעל `200` שורות תחת `services/`, `shared/`, `evals/` עם שער CI קשיח `scripts/check_line_limits.py`), עם **27 כלי `MCP Gateway`**, **30 נושאי Kafka**, **80 תרחישי Evals דטרמיניסטיים**, **פאנלי Grafana 25–28** ו**תיקייה 15 ב-Postman**.

## דרישות פונקציונליות (Phase 10 — FR-10.1 עד FR-10.13)

| מזהה | מודול / יכולת | דרישה פונקציונלית | רמת HITL / מדד הצלחה | עדיפות |
| :--- | :--- | :--- | :---: | :---: |
| **FR-10.1** | **MCP Security Firewall & Pinning** | חתימת `SHA-256` לכל `tools/list` מ-26 מחברי MCP, סריקת `Tool Poisoning` וזיהוי `Rug Pull` מול Lockfile מתמיד. | `CRITICAL` HITL (`mcp_pin_override`, `600s`) | P0 |
| **FR-10.2** | **Sandboxed CI Healer** | שדרוג `ci_healer.py` עם `sandbox_runner.py` (`E2B` / `Docker` / `Mock`) להרצת Patch + `pytest` + `ruff` והצמדת הוכחת מעבר ל-PR. | `HIGH` HITL (`ci_verified_pr_open`, `1800s`) | P0 |
| **FR-10.3** | **Extended HITL Rollback & `/approve_low`** | מבצעי `Undo` ל-`GitHub`, `Jira`, `Todoist/Notion` ו-`save_learning` (Soft-Expire), ופקודת `/approve_low` + `POST /hitl/actions/batch-approve` לפעולות `LOW` בלבד. | `LOW` Batch + `admin`/`developer` Undo | P0 |
| **FR-10.4** | **Bilingual RAG & LLM/Cross-Encoder Reranker** | הרחבת שאילתות עברית↔אנגלית (`bilingual_terms.py`) ושדרוג `reranker.py` למצב `RERANKER_MODE` (`gemini`/`cross_encoder`/`lexical`). | שיפור Precision@5 בעברית↔אנגלית | P0 |
| **FR-10.5** | **Dense Semantic Cache v2** | שדרוג `semantic_cache.py` עם `semantic_cache_embedder.py` (Dense Embeddings + `3-gram` Fallback) ובידוד `tenant_id` קשיח. | `0%` דליפת קאש בין טננטים | P1 |
| **FR-10.6** | **Persistent Knowledge Graph + Multi-Hop BFS** | התמדת קשתות `BiTemporalKnowledgeGraph` ב-PostgreSQL (`kg_store.py` + Alembic `002_phase10_tables`) וחישוב `Blast Radius` רב-שלבי (`traverse_blast_radius`). | שרידות אחרי Restart + עומק 3 | P1 |
| **FR-10.7** | **ModelRouter Context Caching & EWMA** | `model_router_cache.py` לתמיכת Gemini Context Caching, מעקב `EWMA Latency` למעבר יזום לפני Timeout, ואכיפת תקציב יומי לטננט. | חיסכון עלות ומניעת חריגת תקציב | P1 |
| **FR-10.8** | **NL-to-Playbook DAG Compiler** | פקודת `/playbook <תיאור>` בטלגרם ו-`POST /api/v1/playbooks/compile` הממירים NL ל-`PlaybookDAG` מאומת (`Pydantic` + מניעת לולאות) עם הרצה על `scheduler_service` + `DBOS`. | `MEDIUM` HITL (`playbook_activate`, `1800s`) | P0 |
| **FR-10.9** | **Service Catalog & 27 MCP Tools** | קטלוג ל-10 המיקרוסרוויסים (`Gold`/`Silver`/`Bronze`/`NeedsAction`) חשוף ב-`GET /api/v1/catalog/scorecards` ו-3 כלי MCP חדשים (`get_service_scorecard`, `get_blast_radius`, `compile_playbook` — **27 כלים סה"כ**). | Read-Only + משימת תיקון בירידת ציון | P1 |
| **FR-10.10** | **Smart Hebrew Voice Summarizer** | החלפת חיתוך `800` התווים ב-`voice_summarizer.py` לסיכום עברי מדובר טבעי (`25–35s`, ~90–120 מילים) עם כפתורי Inline בטלגרם. | Read-Only | P1 |
| **FR-10.11** | **Adversarial Consensus (SRE & Finance)** | `adversarial_consensus.py` (`Proposer` מול `Critic`) ל-`IncidentSREAgent` ו-`MarketAndPortfolioWatcherAgent` עם `confidence_score` וסף `0.65`. | סינון התראות מתחת ל-`0.65` | P1 |
| **FR-10.12** | **Nightly Red-Team Fuzzer** | `evals/redteam_fuzzer.py` להזרקת מתקפות Prompt Injection, Tool Shadowing ודליפת PII וייצוא מועמדי רגרסיה ל-`guardrails_redteam.jsonl`. | `LOW` HITL (`redteam_dataset_append`) + `evals_nightly.yml` | P1 |
| **FR-10.13** | **200-Line Refactor & Live CI Gate** | פיצול כל 24 הקבצים החורגים מ-`200` שורות, הוספת `scripts/check_line_limits.py` ל-`ci.yml`, ו-`80/80` Evals ב-`--strict`. | **0 קבצים מעל 200 שורות** | P0 |

---

# PRD — שלב 11: MCP Expansion — DevOps, Social/Product & Travel/Health (`devworkspace-ops-crew`)

- **תאריך עדכון:** `2026-12-13`

## מטרת העדכון (Phase 11 — Tracks 1–4)

הרחבת שכבת מחברי ה-MCP החיצוניים של `ops-agent-service` ב-**14 מחברי Read-Only חדשים** (**40 מחברי MCP חיצוניים סה"כ**) תוך שמירה קשיחה על תקרת **200 שורות לקובץ**, Allowlists לקריאה בלבד (`PermissionError` על כל כלי כתיבה), עטיפת `<untrusted_data>` ותקצוב פלט `@budget_tool_output()` עם `in_memory_fallback` מלא:

| מזהה | מסלול | מחברי MCP (Read-Only) | שילוב סוכנים | עדיפות |
| :--- | :--- | :--- | :--- | :---: |
| **FR-11.1** | **Phase 11A — DevOps & Engineering** | `Context7`, `Playwright`, `Sentry`, `Docker` (`DevOpsMCPBundle`) | `FastOpsAgent` (11A פעילים), `IncidentSREAgent` (`sentry`, `docker`) | P0 |
| **FR-11.2** | **Phase 11B — Social, Design & Product** | `Figma`, `Linear`, `Telegram`, `Threads/Meta`, `Discord`, `Reddit` (`SocialProductMCPBundle`) | `CreativeAndBrandStudioAgent` (`figma`, `threads`), `GitHubDevOpsAgent` (`linear`), `ExecutiveChiefOfStaffAgent` / `CRMAndFollowUpAgent` (`telegram`, `discord`, `reddit`) | P0 |
| **FR-11.3** | **Phase 11C — Travel, Health & Content** | `Flights/Amadeus`, `Strava`, `Garmin`, `RSS/HN/ArXiv` (`TravelHealthMCPBundle`) | `VacationAndStayPlannerAgent` (`flights`), `ExecutiveChiefOfStaffAgent` (`strava`, `garmin`, `rss`) | P0 |
| **FR-11.4** | **Phase 11 Integration & Governance** | איחוד ל-`MCPToolBundle`, הגדרות `OpsAgentSettings` + `.env.example`, בדיקות יחידה ואימות `AGENTS.md` מלא | כלל סוכני `ops-agent-service` (`<=200 LOC` לכל קובץ) | P0 |

---

# PRD — שלב 12: APEV Orchestrator (`Analyze → Plan → Execute → Verify`)

- **תאריך עדכון:** `2026-12-14`

## מטרת העדכון (Phase 12 — Verified Agentic Execution)

הוספת צינור תזמור מובנה בדפוס **APEV (`Analyze → Plan → Execute → Verify`)** ב-`ops-agent-service` המאחד בין `AgentGuardrails`, `ContextManager`, `InMemoryDurableRunner`/`DBOS`, `ModelRouter`, `hitl-service` ושידור `SSE` חי — עם לולאת `Replan` מוגבלת כאשר שלב האימות נכשל.

| מזהה | מודול / יכולת | דרישה פונקציונלית | עדיפות |
| :--- | :--- | :--- | :---: |
| **FR-12.1** | **APEV Orchestrator** | מימוש `services/ops_agent_service/apev_orchestrator.py` (`<=200 LOC`) המריץ 4 שלבים עמידים (`analyze` → `plan` → `execute` → `verify`) עם `Replan` עד `APEV_MAX_REPLANS`. | P0 |
| **FR-12.2** | **APEV HTTP & SSE API** | חשיפת `POST /api/v1/ops/apev/run` ו-`POST /api/v1/ops/apev/stream` (`text/event-stream`) המשדרים אירועי ביניים (`apev_analyze`, `apev_plan`, `apev_execute`, `apev_verify`, `apev_replan`, `final_answer`). | P0 |
| **FR-12.3** | **Config & Kubernetes Sync** | הוספת `APEV_ENABLED`, `APEV_MAX_REPLANS`, `APEV_VERIFY_MIN_CONFIDENCE` ל-`config.py`, `.env.example` ו-`infra/k8s/base/configmap.yaml`, ופריסה מעודכנת ב-Kubernetes. | P0 |

---

# PRD — Phase 13 — Existing Agents Architecture Upgrades (`devworkspace-ops-crew`)

- **תאריך עדכון:** `2026-12-17`

## מטרת העדכון (Phase 13)

שדרוג ארכיטקטוני ממוקד לסוכנים הקיימים ב-`ops-agent-service` להקטנת עומס כלים והקשר, צמצום Latency/RPM, העמקת תזמור ה-APEV, חיבור `IncidentSREAgent` ל-Kafka/KG בזמן אמת והרחבת מנוע ה-`AdversarialConsensusEngine` לתחומי `security` ו-`release` — תוך עמידה קשיחה בתקרת **<=200 שורות קוד לקובץ** (`scripts/check_line_limits.py`), **0 שינויים ב-`app/`** ותאימות לאחור מלאה.

## דרישות פונקציונליות (Phase 13 — FR-13.1 עד FR-13.5)

| מזהה | שדרוג / מודול | דרישה פונקציונלית | עדיפות |
| :--- | :--- | :--- | :---: |
| **FR-13.1** | **Dynamic Tool Filter (`FastOpsAgent`)** | סינון דינמי דו-לשוני (עברית/אנגלית) ב-`tool_router.py` המצמצם >30 כלים מוזרקים ל-`<=8` כלים רלוונטיים (`fast_ops_max_tools=8`), עם Fallback בטוח ל-`workspace`+`github_devops` בציון `0` ושמירת תאימות מלאה כש-`prompt=None`. | P0 |
| **FR-13.2** | **Two-Stage Domain Router (`OpsSupervisor`)** | סיווג דומיינים דו-לשוני ב-`domain_router.py` (`core`, `sre_security`, `governance`, `personal`, `business_sales`, `lifestyle`, `finance`) הבונה ~6–8 סוכנים פעילים במקום 27, עם תאימות מלאה לדגלי שלבים מפורשים ול-`prompt=None`. | P0 |
| **FR-13.3** | **Dynamic DAG Planner & Consensus Verifier (`APEVOrchestrator`)** | פירוק דינמי ל-DAG מבוסס `ServiceCatalog` + `domain_router` ב-`apev_planners.py` עם `depends_on`, `agent_name`, `requires_hitl`, תמיכת משוב ב-`replan`, ואימות פלט מול `AdversarialConsensusEngine`. | P0 |
| **FR-13.4** | **Real-Time Kafka SRE Swarm + KG Blast Radius (`IncidentSREAgent`)** | שליפת DLQ חיה ב-`sre_dlq_client.py` (Timeout של `3s` + `in_memory_fallback`), העשרת `IncidentDiagnosis` ב-`bfs_blast_radius` מה-Knowledge Graph, וניתוב `ops.dlq` והתראות SRE ב-`event_swarm_router.py` עם Debounce של `60s`. | P0 |
| **FR-13.5** | **Adversarial Consensus (`security`/`release`) + Lightweight LLM Critic** | הרחבת `ConsensusVerdict` ו-`AdversarialConsensusEngine` לתחומי `security` ו-`release` עם כללים דטרמיניסטיים ב-`consensus_critics.py`, Hook אופציונלי `ENABLE_LLM_CRITIC` (`gemini-3.5-flash-lite`) ל-`HIGH`/`CRITICAL` עם Fallback דטרמיניסטי שקט, וחיווט ל-`AppSecTriageAgent` ו-`ReleaseCaptainAgent`. | P0 |

## דרישות לא-פונקציונליות ובדיקות (Phase 13 NFRs)

- **ממשל קוד (`AGENTS.md`):** כל קובץ Python חדש או מעודכן נשאר **<=200 שורות** (`scripts/check_line_limits.py`), עם **0 עריכות ב-`app/`**.
- **בדיקות אופליין (`tests/`):** 5 קובצי בדיקות חדשים ללא תלות ברשת חיצונית (`test_tool_router.py`, `test_domain_router.py`, `test_apev_dag_consensus.py`, `test_sre_swarm_blast_radius.py`, `test_consensus_security_release.py`).

---

# PRD — Phase 14 — Specialist Agents Expansion & K8s Sync (`devworkspace-ops-crew`)

- **תאריך עדכון:** `2026-12-17`

## מטרת העדכון (Phase 14)

הרחבת מערך הסוכנים של `ops-agent-service` ב-**4 סוכנים מומחים חדשים** (QA/E2E, DBA/Migrations, Fitness & Wellness, ו-Eval/Prompt Quality) המחווטים דרך `agents_phase14.py` (`<=120 LOC`) ו-`domain_router.py` (דו-לשוני HE/EN), לצד הצמדת `tokenizers<1.0` ב-`requirements.txt` וסנכרון מניפסטים של Kubernetes (`infra/k8s/base/configmap.yaml` + אימות `Kustomize` ב-`local` ו-`prod`) — תוך עמידה קשיחה בתקרת `<=200 LOC` ו-**0 עריכות ישירות ב-`agents.py`, `ops_run.py`, `ops_apev.py`, `apev_orchestrator.py` וב-`app/`**.

## דרישות פונקציונליות (Phase 14 — FR-14.1 עד FR-14.6)

| מזהה | מודול / סוכן | דרישה פונקציונלית | עדיפות |
| :--- | :--- | :--- | :---: |
| **FR-14.1** | **`QAPlaywrightAndE2EAgent`** (`agents_qa.py`) | בדיקת `run_e2e_smoke_audit` המשלבת Playwright, Sentry ו-Context7 MCP; החזרת `status`, `findings` ו-`release_blocker`, והפקדת `qa_e2e_bug_issue` / `qa_release_hold` דרך `hitl-service` כש-`release_blocker=True`. | P0 |
| **FR-14.2** | **`DatabaseAndMigrationGuardianAgent`** (`agents_dba.py`) | סריקה סטטית `audit_migration_safety` לזיהוי פעולות מסוכנות/נועלות ב-Alembic/SQL + הפקדת `dba_migration_review_issue` ב-`high`/`critical`; ו-`analyze_query_plan_readonly` המוגבל קשיח ל-`SELECT`/`EXPLAIN` בלבד עם `LIMIT` כפוי ו-Fallback. | P0 |
| **FR-14.3** | **`FitnessAndWellnessCoachAgent`** (`agents_fitness.py`) | `build_daily_readiness_brief` המשלב Strava, Garmin, תחזית Tomorrow.io ועומס יומן לחישוב `readiness_score` (`0..100`), עומס אימון מומלץ, חלון זמן וסיכום בוקר קצר בעברית. | P1 |
| **FR-14.4** | **`EvalAndPromptQualityAgent`** (`agents_eval_quality.py`) | `analyze_hitl_feedback_loop` השולף פעולות `rejected`/`edited` מ-`hitl-service` (Timeout `3s` + Fallback), מקבץ דפוסי כשל ומגיש הצעות `eval_prompt_improvement_proposal` דרך HITL בלבד (ללא עריכה אוטומטית של פרומפטים או קוד). | P0 |
| **FR-14.5** | **Wiring, Config & Dependency Pin** | חיווט מרוכז ב-`agents_phase14.py` (`<=120 LOC`), הרחבת מילות מפתח HE/EN ב-`domain_router.py`, הגדרות `phase14_agents_enabled`, `qa_e2e_timeout_seconds`, `dba_explain_limit`, `eval_quality_lookback_hours` ב-`config.py`, והצמדת `tokenizers<1.0` ב-`requirements.txt`. | P0 |
| **FR-14.6** | **Kubernetes ConfigMap & Kustomize Sync** | הוספת בלוקי משתני סביבה של Phase 13 ו-Phase 14 ב-`infra/k8s/base/configmap.yaml`, ביקורת `ops-agent-service.yaml`, ואימות `kubectl kustomize` עבור `overlays/local` ו-`overlays/prod`. | P0 |

## דרישות לא-פונקציונליות וממשל (Phase 14 NFRs)

- **תקרת מודולריות ובידוד קבצים:** כל קובץ Python חדש/מעודכן `<=200 LOC` (`agents_phase14.py <= 120 LOC`), **0 עריכות** ב-`agents.py`, `ops_run.py`, `ops_apev.py`, `apev_orchestrator.py` ו-`app/`.
- **בטיחות ואופליין:** כל כתיבה מנותבת דרך `HITL`, קריאות DB מוגבלות ל-Read-Only בלבד, ו-4 קובצי בדיקות חדשים (`test_agents_qa.py`, `test_agents_dba.py`, `test_agents_fitness.py`, `test_agents_eval_quality.py`) פועלים 100% אופליין.

---

# PRD — Phase 15 — Self-Hosted Voice Task Agent (`devworkspace-ops-crew`)

- **תאריך עדכון:** `2026-12-17`

## מטרת העדכון (Phase 15)

הקמת **סוכן משימות קולי בזמן אמת ב-Self-Hosted WebRTC** (ללא ספקי טלפוניה בתשלום) המאפשר למפתח לדבר בעברית ישראלית טבעית מהטלגרם או מהרכב/בלוטות' דרך אפליקציית Mobile PWA, ליצור משימות ב-Workspace לאחר אישור קולי מפורש, לשמור אותן בהתמדה ב-SQLite דרך `mcp-server-service` ולקבל אישור חזרה בטלגרם.

## דרישות פונקציונליות (Phase 15 — FR-15.1 עד FR-15.5)

| מזהה | מודול / שירות | דרישה פונקציונלית | עדיפות |
| :--- | :--- | :--- | :---: |
| **FR-15.1** | **`voice-agent` (`services/voice_agent/`)** | Worker מבוסס LiveKit Agents + Gemini Live API (`RealtimeModel`) עם VAD/Barge-in, פרומפט עברי השומר מונחי DevOps באנגלית, חובת אישור קולי של משפט אחד (`confirmed=True`) לפני כתיבה, גשר `MCPTaskBridge` עם Fallback עברי ו-`GET /health` בפורט `8081`. | P0 |
| **FR-15.2** | **Voice Token & Auth (`api_gateway/voice_token.py`)** | נקודת קצה `POST /api/v1/voice/token` התומכת ב-`X-Voice-Access-Key` (השוואת זמן קבוע) או ב-`launch_token` חד-פעמי חתום HS256 (`purpose="voice_launch"`, Allowlist של `TELEGRAM_ALLOWED_USER_IDS`, מניעת Replay ע"י `jti` TTL store), ומנפיקה LiveKit Room JWT ל-15 דקות (`ops-voice-*`) ללא דליפת סודות. | P0 |
| **FR-15.3** | **MCP Persistent Voice Tasks (`tools_voice_tasks.py`)** | רישום 2 כלי MCP חדשים ב-`TOOL_REGISTRY` (`27 -> 29` כלים): `create_workspace_task` (`DEV_ADMIN_ROLES`) ו-`list_recent_tasks` (`READ_ONLY_ROLES`) עם התמדה ב-SQLite (`VOICE_TASKS_DB_PATH`), ניתוב אופציונלי ל-APEV (`VOICE_ROUTE_TO_APEV`) ופרסום אירוע `ops.run.completed` ל-Kafka. | P0 |
| **FR-15.4** | **Telegram `/call` & Completion Dispatch** | פקודת `/call` וכפתור מקלדת `"🎙️ שיחה קולית"` ב-`notification-service` האוכפים Allowlist, מנפיקים `launch_token` ל-120 שניות ושולחים 2 כפתורים (`🎙️ פתח שיחה בטלגרם` Mini App + `🌐 פתח בדפדפן (לרכב/בלוטות')`); ועיצוב ייעודי ב-`dispatcher.py` לאירועי `ops.run.completed` ממקור `voice_webrtc`. | P0 |
| **FR-15.5** | **Mobile-First PWA, LiveKit & Infra** | אפליקציית `web/voice-pwa/` (עברית RTL, Liquid Glass כהה, LiveKit WebRTC, מחיקת `launch_token` מההיסטוריה ב-`replaceState`, Waveform חי, Wake Lock ו-Nginx proxy ל-`/api/v1/voice/` ו-`/livekit/`), תצורת `infra/livekit/livekit.yaml`, שירותי `livekit-server`/`voice-agent`/`voice-pwa` ב-Docker Compose ו-Kubernetes Kustomize (`local` + `prod`). | P0 |

## דרישות לא-פונקציונליות וממשל (Phase 15 NFRs)

- **תקרת מודולריות (`AGENTS.md`):** כל קבצי ה-Python החדשים והמעודכנים תחת `services/` עומדים בתקרת `<=200 LOC` (`scripts/check_line_limits.py` PASS) ו-`0` עריכות ב-`app/`.
- **אפס תלות בספקי טלפוניה בתשלום:** LiveKit עצמאי מקומי עם מתג משתני סביבה בלבד ל-LiveKit Cloud Free Tier, וכיסוי בדיקות אופליין מלא ב-`tests/voice_agent/`.

---

# PRD — Phase 16 — Enterprise Standards, AG-UI Control Plane & Autonomous Intelligence (`devworkspace-ops-crew`)

- **תאריך עדכון:** `2026-12-18`

## מטרת העדכון (Phase 16)

יישור `DevWorkspace Ops Crew` לסטנדרטים הארגוניים של 2026 — פרוטוקול `MCP 2026-07-28`, ממשק שליטה וניהול חי (`Ops Control Plane` מעל `AG-UI` + `A2UI`), זהות סוכנית והאצלת הרשאות (`RFC 8693`/`8707`/`9207` + `CIMD` + `SPIFFE` + `OWASP Agentic Top 10 2026`), כישורים פרוצדורליים מאומתים (`Agent Skills SKILL.md` + `SkillScanner`), תצפיתיות `OpenTelemetry GenAI SemConv v0.1.0` עם הערכת Traces מקוונת (`Online Trace Eval`), ופריסות `Shadow & Canary` בטוחות עם Rollback אוטומטי — תוך שמירה קשיחה על תקרת `<=200 LOC` לכל קובץ Python ו-`0` עריכות ב-`app/`.

## דרישות פונקציונליות (Phase 16 — FR-16.1 עד FR-16.6)

| מזהה | מסלול / מודול | דרישה פונקציונלית | עדיפות |
| :--- | :--- | :--- | :---: |
| **FR-16.1** | **MCP `2026-07-28` Specification** (`protocol_2026.py`, `tasks_extension.py`, `server.py`) | תמיכה ב-Stateless Core (`MCP-Protocol-Version: 2026-07-28`), `server/discover`, כותרות `Mcp-Method`/`Mcp-Name` (SEP-2243), `MRTR` (`resultType: "input_required"` + `inputResponses`, SEP-2322), הרחבת `io.modelcontextprotocol/tasks` (`tasks/create|get|update`, `subscriptions/listen`), רמזי Cache (`ttlMs`/`cacheScope`, SEP-2549) ו-`MCP Apps` תוך תאימות מלאה ל-29 הכלים הקיימים. | P0 |
| **FR-16.2** | **Ops Control Plane (`AG-UI` + `A2UI`)** (`ag_ui_router.py`, `web/control-plane/`) | חשיפת `POST /api/v1/ag-ui/stream` (`SSE` עם `RUN_STARTED`, `STATE_SNAPSHOT`, `TOOL_CALL_START`, `A2UI_SURFACE_UPDATE`, `HITL_INTERRUPT`, `TEXT_MESSAGE_CONTENT`, `RUN_FINISHED`) ו-`GET /api/v1/ag-ui/surfaces/demo` עם משטחי `A2UI` דקלרטיביים מאומתי Pydantic (`sanitize_a2ui_surface` ללא HTML/XSS) וממשק `web/control-plane/` RTL כהה ל-HITL v2, APEV DAG, KG Blast Radius ו-Audit Replay. | P0 |
| **FR-16.3** | **Agentic Identity & OWASP 2026** (`shared/token_exchange.py`, `token_exchange_router.py`, `evals/owasp_agentic_2026.py`) | האצלת טוקנים `RFC 8693` עם צמצום הרשאות קשיח (`scope attenuation`, `ttl<=300s`), מחווני משאב `RFC 8707`, אימות מנפיק `RFC 9207`, נקודות קצה `POST /oauth/token`, `GET /.well-known/oauth-client-metadata` (`CIMD`) ו-`POST /auth/spiffe/verify` (`SPIFFE`), ומבחן ביקורת דטרמיניסטי `OWASP Agentic Top 10 2026` (`ASI01`–`ASI10`). | P0 |
| **FR-16.4** | **Procedural Agent Skills (`SKILL.md` + `SkillScanner`)** (`skill_registry.py`, `skill_scanner.py`) | סורק אבטחה סטטי בסגנון `SkillSpector` לחסימת הזרקות פרומפט, תווי Unicode סמויים, דליפת סודות, RCE ו-wildcard tools; רישום `SKILL.md` עם Progressive Disclosure דו-לשוני (HE/EN); וזיקוק ריצות APEV מוצלחות להצעת `skill_register_proposal` (`MEDIUM` HITL, ללא הפעלה אוטומטית). | P0 |
| **FR-16.5** | **OTel GenAI SemConv v0.1.0 & Online Trace Eval** (`shared/genai_semconv.py`, `online_trace_eval.py`) | קבועי ובנאי Spans תקניים ל-`gen_ai.*`, `mcp.*` ו-`a2a.*` עם `record_genai_span` בטוח לאופליין; ודגימת `OnlineTraceEvaluator` על ריצות חיות לחישוב ציון SLA/Guardrails/Groundedness/SemConv והפקת `eval.online.drift_detected` בירידה מתחת לסף. | P1 |
| **FR-16.6** | **Shadow & Canary Agent Rollouts** (`shadow_router.py`) | נתב `ShadowCanaryRouter` התומך במצב `shadow` (הרצה מקבילה למועמד במצב Read-Only קשיח `side_effects_allowed=False` ללא השפעה על הפלט הראשי) ובמצב `canary` (פיצול דטרמיניסטי לפי `tenant_id:session_id` עם Rollback אוטומטי בחריגת שגיאות/איכות). | P1 |

## דרישות לא-פונקציונליות וממשל (Phase 16 NFRs)

- **תקרת מודולריות (`AGENTS.md`):** כל קובץ Python חדש או מעודכן נשמר `<=200 LOC` (`scripts/check_line_limits.py` PASS), עם **0 עריכות ב-`app/`**.
- **עבודה אופליין ותאימות לאחור:** 100% כיסוי בדיקות אופליין ללא תלות ברשת חיצונית (`tests/test_phase16_*.py`), שמירה על כל הטסטים הקיימים ו-`80/80` Evals דטרמיניסטיים ב-`--strict`.

# PRD — Phase 17 — Autonomous Resilience, Multimodal Ops & Verifiable Governance (`devworkspace-ops-crew`)

- **ענף יעד:** `feat/phase17-resilience-multimodal-governance`
- **תאריך עדכון:** `2026-12-20`
- **בסיס ארכיטקטוני:** המשך ישיר ל-Phase 16 (`11` מיקרוסרוויסים + `voice-pwa` + `control-plane`, `33` סוכנים, `40` מחברי MCP חיצוניים Read-Only, `29` כלי `MCP Gateway`, `30+` נושאי Kafka, `MCP 2026-07-28`, `AG-UI` + `A2UI`, `RFC 8693`/`SPIFFE`, `SkillScanner`, `OnlineTraceEvaluator`, `ShadowCanaryRouter`, `518/518` טסטים עוברים, `80/80` Evals דטרמיניסטיים).

## מטרת העדכון (Phase 17)

השלמת המעבר של `DevWorkspace Ops Crew` מפלטפורמת Enterprise תואמת-תקנים למערכת **אוטונומית, חסינה, מולטימודאלית וניתנת לאימות קריפטוגרפי**: הפיכת מנגנון ה-`MRTR` וכותרות `SEP-2243`/`SEP-2549` מ-Phase 16 למערכת K8s Multi-Replica עם `URL-Mode Elicitation` ו-Gateway Enforcement, הוספת **Time-Travel Debugger & Fork-and-Replay** חי ב-`Control Plane`, שדרוג `voice_agent` ל-**Live Vision & Screen-Share**, סגירת לולאת **Prompt & Router Self-Optimizer** (HITL-Gated), אכיפת **Per-Tenant Token Hard-Caps & Auto-Downgrade** בזמן אמת, הקמת **Agentic Chaos & GameDay Engine**, והוספת **Tamper-Evident Cryptographic HITL Ledger** ו-**Outbound A2A Client Mesh** — תוך שמירה קשיחה על תקרת `<=200 LOC` לכל קובץ Python ו-`0` עריכות ב-`app/`.

## דרישות פונקציונליות (Phase 17 — FR-17.1 עד FR-17.7)

| מזהה | מסלול / מודול | דרישה פונקציונלית | רמת HITL / אבטחה | עדיפות |
| :--- | :--- | :--- | :---: | :---: |
| **FR-17.1** | **MCP URL-Mode Elicitation & Gateway Enforcement** (`elicitation_store.py`, `mcp_routing_middleware.py`) | שדרוג ה-`MRTR` מ-Phase 16 ל-Stateless Multi-Replica על גבי Redis (`requestState` משותף עם TTL ו-HMAC signing), תמיכה מלאה ב-`mode: "url"` לזרימות OAuth/סודות Out-of-Band (ללא חשיפת סודות בלקוח), ו-Middleware ב-`api_gateway` האוכף Rate-Limiting, Metering ו-Response Caching לפי כותרות `Mcp-Method`, `Mcp-Name`, `ttlMs` ו-`cacheScope`. | `url` mode חובה לכל סוד/OAuth; בידוד `tenant_id` | P0 |
| **FR-17.2** | **AG-UI Time-Travel Debugger & Fork-and-Replay** (`time_travel.py`, `ag_ui_timetravel.py`, `web/control-plane/`) | שליפת ציר זמן Checkpoints מ-`audit_service` (MongoDB) ו-`durable_runner.py`, עריכת State או החלפת מודל בנקודת ביניים, וביצוע **Fork-and-Replay** חי ב-`POST /api/v1/ag-ui/fork` עם זרימת `STATE_DELTA` והצגת Diff השוואתי (מקור מול ענף מפוצל) בממשק `web/control-plane/`. | `developer`/`admin` RBAC; כתיבות ב-Fork ננעלות ב-`dry_run` או `HITL v2` | P0 |
| **FR-17.3** | **Voice PWA Live Vision & Screen-Share Ops** (`vision_bridge.py`, `web/voice-pwa/`) | הרחבת `services/voice_agent/` ו-`web/voice-pwa/` לקליטת LiveKit Video Track (מצלמה או שיתוף מסך) בדגימה מבוקרת (`<=1 fps`, רזולוציה חסומה) והזרמת פריימים ל-Gemini Live API לצד האודיו הדו-כיווני, עם ניתוב אבחוני חי ל-`IncidentSREAgent` / `QAPlaywrightAndE2EAgent`. | Opt-in מפורש ב-PWA; סינון PII ו-`confirmed=True` לפני כל פעולה | P0 |
| **FR-17.4** | **Closed-Loop Prompt & Router Self-Optimizer** (`prompt_optimizer.py`, `eval.regression.detected`) | האזנה ל-`eval.online.drift_detected` / `eval.regression.detected` ב-Kafka, יצירת וריאציות פרומפט/ניתוב מבוקרות, הרצתן ב-`ShadowCanaryRouter` (`side_effects_allowed=False`) + `evals/runner.py --strict`, והפקת הצעת קידום `prompt_promote_proposal` עם דלתא מדידה בציון ו-Latency. | `MEDIUM` HITL (`prompt_promote_proposal`, ללא קידום אוטומטי) | P1 |
| **FR-17.5** | **Per-Tenant Token Hard-Caps & Auto-Downgrade** (`budget_enforcer.py`, `model_router.py`) | אכיפת תקרת טוקנים ועלות USD בזמן אמת לכל `tenant_id` ו-`run_id` על בסיס Redis Sliding Window (עם In-Memory Fallback): ב-`75%` תקציב מעבר אוטומטי ל-`gemini-3.5-flash-lite`, וב-`100%` עצירה יזומה עם `HITL_INTERRUPT` לבקשת הרחבת תקציב. | אכיפת Hard-Cap קשיחה; הרחבת תקציב דורשת `admin` / HITL | P0 |
| **FR-17.6** | **Agentic Chaos & GameDay Engine** (`chaos_injector.py`, `evals/chaos_gameday.py`) | הזרקת תקלות מבוקרת (MCP timeout, הצפת `ops.dlq`, שגיאות LLM `429`, ניתוק Redis) בסביבת staging/local (חסומה ב-`ENV=prod`), מדידת MTTR ואיכות Graceful Degradation של `ModelRouter`, `MCPFirewall` ו-`IncidentSREAgent`, ופרסום Resilience Scorecard ל-`service_catalog.py`. | חסום קשיח ב-`prod` (`CHAOS_ENABLED=false` כברירת מחדל); `admin` בלבד | P1 |
| **FR-17.7** | **Cryptographic HITL Ledger & Outbound A2A Mesh** (`ledger_signer.py`, `a2a_client_mesh.py`) | שרשור Hash קריפטוגרפי (`SHA-256` + חתימת `JWS`) לכל אישור/דחייה/Rollback של פעולת `HIGH`/`CRITICAL` ב-`audit_service` עם נקודת אימות `GET /api/v1/audit/verify-chain`, ולצדו לקוח **A2A Mesh** ב-`ops_agent_service` לגילוי סוכנים חיצוניים דרך `/.well-known/agent-card.json` והאצלת משימות עם `RFC 8693` Scope Attenuation. | Zero-Bypass חתימת Ledger; Allowlist קשיח לדומיינים חיצוניים ב-A2A | P1 |

## דרישות לא-פונקציונליות וממשל (Phase 17 NFRs)

- **תקרת מודולריות (`AGENTS.md`):** כל קובץ Python חדש או מעודכן נשמר `<=200 LOC` (`scripts/check_line_limits.py` PASS), עם **0 עריכות ב-`app/`**.
- **אבטחה ובידוד סביבות:** `chaos_injector.py` חסום קשיח ב-Production; `a2a_client_mesh.py` מאמת JWS של `agent-card.json` ועוטף כל תשובה חיצונית ב-`<untrusted_data>`; `elicitation_store.py` אוסר העברת סודות ב-`form` mode.
- **עבודה אופליין ותאימות לאחור:** 100% כיסוי בדיקות אופליין ללא רשת חיצונית (`tests/test_phase17_*.py`), הרחבת `evals/datasets/` ל-**90/90** תרחישים דטרמיניסטיים ב-`--strict`, והוספת תיקייה `17` ב-Postman ופאנלים 29–32 ב-Grafana.

## מחוץ להיקף (Out of Scope)

- הפעלת Chaos Injection בסביבת Production חיה.
- קידום אוטומטי של פרומפטים או מודלים ללא אישור HITL מפורש.
- שמירת הקלטות וידאו גולמיות מ-`voice-pwa` בדיסק (עיבוד פריימים בזיכרון בלבד).

# PRD — Phase 18 — Local PC Ops Bridge (Layer 1: Safe Files, Apps & Governed PowerShell) (`devworkspace-ops-crew`)

- **ענף יעד:** `feat/phase18-local-pc-ops-bridge`
- **תאריך עדכון:** `2026-12-20`
- **בסיס ארכיטקטוני:** המשך ישיר ל-Phase 17.9 (`11` מיקרוסרוויסים + `voice-pwa` + `control-plane`, `33` סוכנים, `40` מחברי MCP Read-Only, `29` כלי `MCP Gateway`, `HITL v2`, `Cryptographic HITL Ledger`, `RFC 8693`, `546/546` טסטים עוברים, `90/90` Evals דטרמיניסטיים).

## מטרת העדכון (Phase 18 — Layer 1)

הרחבת `DevWorkspace Ops Crew` לביצוע משימות אמיתיות ומאובטחות על מחשב ה-Windows המקומי של המשתמש מתוך טלגרם, שיחת `/call` הקולית ו-`Control Plane` — באמצעות **Local PC Bridge Daemon** ייעודי המאזין מקומית (`127.0.0.1:8787`), חשוף כ-5 כלי MCP חדשים תחת `mcp_server_service`, ומוגן בארכיטקטורת **Zero-Trust**: Folder/App/Command-Alias Allowlists קשיחים, Hard Deny-List למניעת גישה לקבצי מערכת וסודות, מדרג **HITL v2** (`MEDIUM`/`CRITICAL` עם `dry_run_preview` וחתימת Ledger קריפטוגרפית), ו-**Kill Switch** מיידי (`/pc stop`).

## דרישות פונקציונליות (Phase 18 — FR-18.1 עד FR-18.4)

| מזהה | מסלול / מודול | דרישה פונקציונלית | רמת HITL / אבטחה | עדיפות |
| :--- | :--- | :--- | :---: | :---: |
| **FR-18.1** | **Native Windows Local PC Bridge** (`services/local_pc_bridge/`) | שירות FastAPI מקומי המאזין ל-`127.0.0.1:8787` בלבד (נגיש מ-Docker דרך `host.docker.internal:8787`), מאומת ב-`HMAC-SHA256` (חלון אנטי-Replay `60s`), ומממש שכבה 1: סטטוס מערכת (`CPU/RAM/Disk/Top Processes`), רשימה/קריאה/ארגון קבצים ב-Folder Allowlist, פתיחת אפליקציות מ-App Allowlist, והרצת פקודות PowerShell מ-Alias Allowlist בלבד (ללא Shell גולמי). | `127.0.0.1` bind בלבד; חסימת Path Traversal, `.env`, `.ssh`, `secrets/`, `C:\Windows`, `System32` | P0 |
| **FR-18.2** | **MCP Gateway PC Tools & HITL v2 Policies** (`tools_pc_bridge.py`, `handlers_phase18.py`, `policies.yaml`) | הוספת 5 כלי MCP חדשים (`29 -> 34` כלים): `pc_system_stats`, `pc_list_files` (Read-Only), `pc_move_or_organize_files` (`MEDIUM`), `pc_launch_app` (`MEDIUM`) ו-`pc_run_powershell_alias` (`CRITICAL`, `allow_auto_approve: false`, `dry_run_preview`), עם חתימה אוטומטית ב-`ledger_signer.py` לכל פעולה `CRITICAL`. | `MEDIUM` / `CRITICAL` HITL v2 + Cryptographic Ledger | P0 |
| **FR-18.3** | **`LocalPCOpsAgent` & Telegram `/pc` Control** (`agents_pc_ops.py`, `pc_commands.py`) | סוכן מומחה #34 (`LocalPCOpsAgent`) המחווט ל-`domain_router.py` (עברית/אנגלית) עם עטיפת `<untrusted_data>` לכל פלט מהמחשב, ופקודות טלגרם `/pc status`, `/pc apps` ו-`/pc stop` (Kill Switch מיידי הנועל את ה-Bridge ומפרסם `pc.bridge.killed` ב-Kafka). | `admin` RBAC ל-`/pc stop`; Kill Switch ננעל עד איפוס ידני במחשב | P0 |
| **FR-18.4** | **Observability, Evals (`96/96`), Postman 18 & Launcher** (`scripts/start_pc_bridge.ps1`) | סקריפט הפעלה חד-לחיצה ל-Windows, סנכרון `.env.example`/`docker-compose.yml`/`configmap.yaml`/`secret.example.yaml`, תיקייה `18` ב-Postman, והרחבת `evals/datasets/` ב-6 תרחישי אבטחת PC Bridge (`96/96` ב-`--strict`). | `PC_BRIDGE_SECRET` ב-Secret בלבד (לא ב-ConfigMap) | P1 |

## דרישות לא-פונקציונליות וממשל (Phase 18 NFRs)

- **תקרת מודולריות (`AGENTS.md`):** כל קובץ Python חדש או מעודכן נשמר `<=200 LOC` (`scripts/check_line_limits.py` PASS), עם **0 עריכות ב-`app/`**.
- **Zero Arbitrary Shell Execution:** ה-Bridge אינו מקבל מחרוזות PowerShell חופשיות — רק `command_alias` מוגדר מראש + ארגומנטים מסוננים ללא תווי Shell (`;`, `|`, `&`, `` ` ``, `$()`, `>`, `<`).
- **עבודה אופליין ותאימות לאחור:** 100% כיסוי בדיקות אופליין ללא הפעלת אפליקציות או PowerShell אמיתי ב-CI (`InMemoryPCBridgeClient` + tmp_path), שמירה על כל `546` הטסטים הקיימים והרחבה ל-`96/96` Evals דטרמיניסטיים.

## מחוץ להיקף (Out of Scope — Phase 18 Layer 1)

- שליטת GUI חופשית בעכבר ומקלדת (`pyautogui` / UI Automation) — מיועד לשכבה 2 עתידית (Phase 18.5 / 19).
- מחיקה לצמיתות (`Remove-Item -Recurse -Force`) או גישה לתיקיות מערכת/סודות (`C:\Windows`, `System32`, `.ssh`, `.env`, `secrets/`).
- חשיפת ה-Local PC Bridge לרשת הציבורית (`0.0.0.0`).

---

# PRD — Phases 19–23 — Service Expansion Suite (`devworkspace-ops-crew`)

- **ענפי יעד:** `feat/phase19-webhook-ingestion-service`, `feat/phase20-document-ingestion-service`, `feat/phase21-memory-consolidation-service`, `feat/phase22-pc-bridge-gui-layer2`, `feat/phase23-israel-lifeops-service`
- **תאריך עדכון:** `2026-12-20`
- **בסיס ארכיטקטוני:** המשך ישיר ל-Phase 18.5 (`11` מיקרוסרוויסים + `local_pc_bridge` + `voice-pwa` + `control-plane`, `34` סוכנים, `40` מחברי MCP Read-Only, `34` כלי `MCP Gateway`, `560/560` טסטים עוברים, `96/96` Evals דטרמיניסטיים).

## מטרת העדכון (Phases 19–23)

הרחבת הפלטפורמה ב-4 מיקרוסרוויסים עצמאיים חדשים (`webhook_ingestion_service`, `document_ingestion_service`, `memory_consolidation_service`, `israel_lifeops_service`) ובשדרוג **Layer 2 (GUI & Screen Automation)** ל-`local_pc_bridge` — תוך שמירה קשיחה על תקרת `<=200 LOC` לכל מודול Python, `0` עריכות ב-`app/`, הגנת `HITL v2` + `Cryptographic Ledger`, וביצוע אופליין דטרמיניסטי מלא ב-CI.

## דרישות פונקציונליות (FR-19 עד FR-23)

| מזהה | שלב / שירות | דרישה פונקציונלית | רמת HITL / אבטחה | עדיפות |
| :--- | :--- | :--- | :---: | :---: |
| **FR-19** | **Phase 19 — `webhook_ingestion_service` (`:8010`)** | פיצול קליטת Webhooks (`GitHub`, `Gmail`, `Alertmanager`, `WhatsApp`) מ-`api_gateway`, אימות חתימות HMAC לכל ספק, Deduplication ב-`Redis`, ניהול ו-Replay של `ops.dlq`, ו-2 כלי MCP (`34 -> 36`). | `HMAC` קשיח; `admin` RBAC + `HIGH` HITL ל-DLQ Replay | P0 |
| **FR-20** | **Phase 20 — `document_ingestion_service` (`:8011`)** | עיבוד מסמכים מולטימודאליים: OCR בעברית/אנגלית, חילוץ טבלאות מ-PDF סרוקים, קבלות, חשבוניות וחוזים ל-JSON מובנה ב-`PostgreSQL`, פרסום `doc.ingested` לאינדוקס אוטומטי ב-`rag_service`, סוכן #35 (`DocumentIngestionAgent`) ו-3 כלי MCP (`36 -> 39`). | Pre-LLM PII Redaction + `<untrusted_data>` + הגבלת גודל קובץ | P0 |
| **FR-21** | **Phase 21 — `memory_consolidation_service` (`:8012`)** | צרכן Kafka אסינכרוני על `agent_runs` ותוצאות HITL המזקק זיכרון אפיזודי וסמנטי ארוך-טווח לפי `tenant_id`, פותר סתירות, מנהל דעיכה (`TTL/decay`), מסנכרן `PostgreSQL` + `ChromaDB`, חושף 3 כלי MCP (`39 -> 42`) ופקודת `/memory` בטלגרם. | בידוד `tenant_id` קשיח; `MEDIUM` HITL למחיקת זיכרון | P0 |
| **FR-22** | **Phase 22 — `local_pc_bridge` Layer 2 (`127.0.0.1:8787`)** | שדרוג ה-Bridge המקומי לשליטת GUI מבוקרת: רשימת חלונות, צילום מסך עם מיסוך PII אוטומטי, מיקוד חלון, לחיצת עכבר והקלדה ב-Window Allowlist בלבד, 3 כלי MCP (`42 -> 45`) ופקודות `/pc screen|windows|stop`. | `CRITICAL` HITL (`allow_auto_approve: false`) + Ledger + Hard Deny-List לחלונות רגישים + Kill Switch | P0 |
| **FR-23** | **Phase 23 — `israel_lifeops_service` (`:8013`)** | שירות Life-Ops ישראלי עם `IsraelLifeOpsAgent` (#36), `4` מחברי Read-Only (`40 -> 44`) ו-`4` כלי MCP (`45 -> 49`): תחבורה ציבורית (GTFS/רכבת ישראל), מעקב חבילות (דואר ישראל/שליחויות), חיפוש שולחנות (`Ontopo` Read-Only + קישור הזמנה) והשוואת מחירי סופרמרקטים, פקודות `/il` ותזמון בוקר ב-`scheduler_service`. | `Read-Only` בלבד + `<untrusted_data>` + Offline Fallbacks ל-CI | P1 |

## דרישות לא-פונקציונליות וממשל (Phases 19–23 NFRs)

- **תקרת מודולריות (`AGENTS.md`):** כל קובץ `.py` חדש או מעודכן נשמר `<=200 LOC` (`scripts/check_line_limits.py` = `0` חריגות), `0` שגיאות `ruff`, ו-**`0` עריכות ב-`app/`**.
- **בדיקות, Evals ו-Postman:** הרחבה מדורגת מ-`96/96` ל-**`116/116` Evals דטרמיניסטיים (`--strict`)** (`+4` לכל שלב), תיקיות Postman `19`–`23`, וכיסוי אופליין מלא ללא קריאות רשת/GUI חיות ב-CI.
- **ממשל סודות ותשתיות:** כל סוד חדש (`WEBHOOK_SIGNING_SECRETS`, `OCR_API_KEY`, `IL_TRANSIT_API_KEY`) נשמר ב-`.env.example` וב-`infra/k8s/base/secret.example.yaml` בלבד — לעולם לא ב-`configmap.yaml` או ב-Git.
- **Phase 22.5 — Live PC Screenshot (`POST /pc/gui/screen` + `/pc screen`):** הרחבת Layer 2 לצילום מסך חי אמיתי בזיכרון בלבד (`PIL.ImageGrab`, ללא שמירה לדיסק, `<=1280x720`, `<=512KB` JPEG) עם שליחה ישירה לטלגרם דרך `sendPhoto` כאשר `PC_GUI_OFFLINE_MOCK=false`, תוך אכיפה בלתי-עקיפה של Hard Deny-List לפני לכידה, RBAC (`developer`/`admin`), Kill Switch (`503`), ומצב `dry_run` אופליין כברירת מחדל ב-CI.
