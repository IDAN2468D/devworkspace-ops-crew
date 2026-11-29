# PRD — השלמת שכבת הסוכנים, הבקרה והתשתיות (`devworkspace-ops-crew`)

## מטרת העדכון
סגירת כלל הפערים שנותרו ב-`devworkspace-ops-crew` בשכבת כלי צוותי הסוכנים, הבקרה, ההערכה והתשתיות — כך שהמערכת תהיה Production-Ready מקצה לקצה עם שרת MCP עצמאי, Guardrails, Context Engineering, Agents Evaluation, Spec-Driven Governance ו-Kubernetes.

## קהל יעד ומשתמשים
- **מפתח / ראש צוות (User):** מפעיל סוכני Ops ותהליכי Dev Lifecycle דרך API, Slack, Telegram ו-Coding Agents.
- **סוכני AI חיצוניים (MCP Clients):** כלי פיתוח כגון Claude Code, Cursor או Antigravity המתחברים לשרת ה-MCP הפנימי של הפרויקט.
- **מראיינים ומגייסים טכניים:** בוחנים את איכות ההנדסה, אבטחת הסוכנים, מדידת האיכות (Evals) ומוכנות הפרודקשן.

## דרישות פונקציונליות (Functional Requirements)

| מזהה | מודול | דרישה פונקציונלית | עדיפות |
| :--- | :--- | :--- | :--- |
| **FR-01** | **Custom MCP Server** | הקמת שרת MCP עצמאי שחושף את יכולות המערכת (Hybrid Search, HITL Queue, Scheduler, Repo/Tests) כ-Tools ו-Resources סטנדרטיים ללקוחות MCP חיצוניים | P0 |
| **FR-02** | **Dev Lifecycle MCP Connectors** | הרחבת `mcp_connectors.py` לחיבורי MCP מלאים עבור **Jira** (קריאה/יצירת משימות), **GitHub** (PRs/Issues/Diffs), **PostgreSQL** (שאילתות Read-Only מאובטחות) והרצת **Tests** | P0 |
| **FR-03** | **Agent Guardrails** | שכבת הגנה אוטומטית על קלט, קריאות כלים ופלט: זיהוי Prompt Injection, מיסוך PII, רשימת הרשאות כלים לפי תפקיד סוכן (`OpsSupervisor` מול `FastOpsAgent`), ומניעת דליפת סודות | P0 |
| **FR-04** | **Context Engineering & Cost Control** | מנגנון ניהול חלון הקשר: תקצוב טוקנים לפי מקטע (System / Memory / RAG / Tools), סינון מידע כפול או סותר (מניעת Context Poisoning/Clash), וחישוב עלות וטוקנים לכל ריצה | P0 |
| **FR-05** | **Agents Evaluation (Evals)** | תשתית הערכה אוטומטית עם תרחישי בוחן (Golden Dataset) הבודקת דיוק בחירת כלים, מניעת הזיות (Groundedness), עמידה ב-Guardrails, זמני תגובה ועלות | P1 |
| **FR-06** | **Spec-Driven & `AGENTS.md`** | הוספת `AGENTS.md`, תיקיית הנחיות סוכנים וקובצי `PRD.md`, `SPEC.md`, `PLAN.md`, `STATE.md` לניהול פיתוח AI-Native | P1 |
| **FR-07** | **Kubernetes & CD + ניקוי `app/`** | הוספת מניפסטים ל-Kubernetes וצינור CD, והכרעה/ניקוי של תיקיית `app/` המונוליתית מול `services/` | P2 |

## דרישות לא-פונקציונליות (NFRs) ויעדי הצלחה (KPIs)
- **מודולריות קוד:** אף קובץ חדש לא יעלה על 200 שורות קוד, תוך הפרדת אחריות ברורה בתוך השירותים הקיימים או שירות MCP נפרד.
- **בטיחות (Guardrails):** חסימה של 100% מתרחישי Prompt Injection ודליפת PII בחבילת הבדיקות, עם Latency נוסף של מתחת ל-50ms בשכבת הבדיקה הדטרמיניסטית.
- **איכות סוכנים (Evals):** ציון Tool Selection Accuracy של >= 90% וציון Groundedness של >= 85% בריצת CI אוטומטית.
- **תצפיתיות (Observability):** חשיפת מדדי `agent_tokens_total`, `agent_cost_usd_total`, `guardrail_blocks_total` ו-`mcp_tool_latency_seconds` ב-Prometheus הקיים (`infra/prometheus/prometheus.yml`).
- **תאימות לאחור:** כל 11 קובצי הבדיקות הקיימים ב-`tests/` וכל 9 תיקיות ה-Postman ממשיכים לעבור ללא שבירת חוזי API.

## מחוץ להיקף (Out of Scope)
- כתיבה מחדש של המערכת ב-Java / Spring Boot.
- בניית ממשק משתמש מלא (Frontend Web/Mobile) או אינטגרציית וידאו D-ID.
