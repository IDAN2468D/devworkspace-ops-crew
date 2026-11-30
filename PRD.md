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
