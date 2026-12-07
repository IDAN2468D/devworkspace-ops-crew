# PRD — שלב 9: Finance Intelligence & Autonomous Self-Improving Platform (`devworkspace-ops-crew`)

- **ענף יעד:** `feat/phase9-finance-markets-autonomous-platform`
- **תאריך יצירה:** `2026-12-07`
- **בסיס ארכיטקטוני:** המשך ישיר לשלב 8.6 (10 מיקרוסרוויסים, `27` סוכנים, `24` מחברי MCP חיצוניים Read-Only, `21` כלי `MCP Gateway`, `22` נושאי Kafka, `HITL v2`, `MongoDB 7` Audit & Replay, `WhatsApp Cloud API`, `Tomorrow.io Weather`, `57/57 Evals`, `248` טסטים עוברים).

## 1. מטרת העדכון (Vision & Executive Summary)

לאחר השלמת שלב 8.6, המערכת מכסה DevOps, אבטחה, LifeOps ו-Lifestyle. מטרת **שלב 9** היא לחבר שני צירים משלימים שיהפכו את `DevWorkspace Ops Crew` למערכת הפעלה פיננסית ותפעולית לומדת 24/7:

1. **ציר 4 — פיננסים, שוק ההון ובקרת הוצאות (Finance & Markets Intelligence):**
   - חיבור שני שרתי MCP פיננסיים חדשים (`Tiingo MCP` לנתוני שוק, מניות, קריפטו ושערי מט"ח `USD/ILS`, ו-`Coupler.io MCP` לאיחוד דאטה מ-`Stripe`, הנהלת חשבונות ודוחות הוצאות) במצב Read-Only קשיח.
   - הוספת 2 סוכנים ייעודיים (`MarketAndPortfolioWatcherAgent` ו-`ExpenseAndCashflowAnalystAgent`) העובדים לצד `FinanceAndInvoicesAgent` הקיים.
2. **ציר 5 — שדרוגי פלטפורמה אוטונומית ולומדת (Self-Improving Platform & Mobile Ops):**
   - **Self-Improving HITL Feedback Loop:** למידה אוטומטית מכל `Reject` או `Reply-to-Edit` בטלגרם/WhatsApp — סימון `eval_candidate` ב-`audit_service`, הרצת Counterfactual Replay והצעת כלל חדש ל-`learned_memory.py` מאחורי אישור `HITL`.
   - **Event-Driven Kafka Swarms:** הפעלת שרשראות סוכנים בזמן אמת מתוך אירועי Kafka חיים (מיילים דחופים, PRs תקועים, אנומליות שוק/תזרים) עם Debouncing של `60s` במקום תלות ב-Cron בלבד.
   - **Voice-First Daily Briefing & Voice HITL:** תדריך בוקר קולי מותאם אישית בטלגרם (`voice_reply.py` + `simli_avatar.py`) המשלב מזג אוויר (`Tomorrow.io`), לו"ז, PRs פתוחים וסקירת שוק `USD/ILS`, עם אפשרות לאשר/לדחות פעולות `HITL` בהודעה קולית בעברית.
   - **24/7 Mobile Ops Control:** פקודות ניהול שירותים מהסמארטפון (`/ops status`, `/ops cost`, `/ops market`, `/ops restart <service>`) מאחורי RBAC של `admin` ו-`HITL CRITICAL`.

## 2. דרישות פונקציונליות — סוכנים ומחברי MCP חדשים (ציר 4)

| מזהה | רכיב / סוכן | תפקיד ודרישה פונקציונלית | רמת HITL | עדיפות |
| :--- | :--- | :--- | :---: | :---: |
| **FR-9.1** | **`Tiingo MCP` (Read-Only)** | שליפת מחירי מניות, קריפטו, שערי מט"ח (`USD/ILS`, `EUR/ILS`) וחדשות פיננסיות עם Redis Cache (`300s` TTL) ו-In-Memory Fallback מלא לבדיקות. | Read-Only | P0 |
| **FR-9.2** | **`Coupler.io MCP` (Read-Only)** | שאילתת דוחות פיננסיים מאוחדים מ-`Stripe`, חשבוניות והוצאות חודשיות עם סינון לפי תקופה וקטגוריה. | Read-Only | P0 |
| **FR-9.3** | **`MarketAndPortfolioWatcherAgent`** | ניטור Watchlist אישי ושערי מט"ח, זיהוי חריגות אחוזיות (`>=3%` יומי או חציית סף יעד), והפקת התראת שוק ממוקדת בטלגרם/WhatsApp. | `LOW` (עדכון כלל התראה) | P0 |
| **FR-9.4** | **`ExpenseAndCashflowAnalystAgent`** | הצלבת הוצאות מ-`Coupler.io` + `Stripe` + קבלות מ-`Gmail`, זיהוי מנויים כפולים/חריגים וסטיית תקציב חודשית (`>15%`), והצעת פעולת התאמה. | `MEDIUM` (התאמת תקציב / התראת חיוב) | P1 |

## 3. דרישות פונקציונליות — פלטפורמה לומדת ואוטונומית (ציר 5)

| מזהה | יכולת פלטפורמה | דרישה פונקציונלית | רמת HITL / אבטחה | עדיפות |
| :--- | :--- | :--- | :---: | :---: |
| **FR-9.5** | **Self-Improving HITL Feedback Loop** | האזנה ל-`hitl.action.decided`; בכל `rejected` או `edited=true`, סימון אוטומטי `eval_candidate=true` ב-`MongoDB 7`, הרצת השוואת Replay, והפקת הצעת `LearnedInsight` חדשה ל-`learned_memory.py`. | `MEDIUM` (`save_learning` — ללא כתיבה אוטומטית לזיכרון) | P0 |
| **FR-9.6** | **Event-Driven Kafka Swarms** | נתב אירועים חי ב-`ops_agent_service` המאזין ל-`webhook.gmail.received`, `webhook.github.received`, `market.threshold.breached` ו-`finance.cashflow.anomaly` ומריץ סוכן ממוקד עם `debouncer.py` (`60s`) ו-`X-Tenant-ID`. | Read-Only + `HITL v2` לכל כתיבה | P0 |
| **FR-9.7** | **Voice-First Daily Briefing & Voice HITL** | הפקת תדריך בוקר קולי בעברית (`07:30` Asia/Jerusalem) הכולל מזג אוויר (ראשון לציון), לו"ז, PRs פתוחים ושער `USD/ILS`, ותמיכה בהודעה קולית לאישור/דחייה של פעולות `HITL` ממתינות. | `HIGH`/`CRITICAL` מחייבים ביטוי אישור מפורש + קוד פעולה | P1 |
| **FR-9.8** | **24/7 Mobile Ops Control** | פקודות טלגרם `/ops status`, `/ops cost`, `/ops market` ו-`/ops restart <service>` לניהול הקונטיינרים/קלאסטר מרחוק (כולל תאימות `Portainer` / `k3s` + `Tailscale`). | `admin` RBAC + `CRITICAL` HITL ל-`restart` (`allow_auto_approve=false`) | P1 |

## 4. דרישות לא-פונקציונליות ויעדי הצלחה (NFRs & KPIs)

- **תקרת מודולריות (`AGENTS.md`):** כל קובץ Python חדש תחת `services/`, `shared/` ו-`evals/` חייב להישאר **עד 200 שורות קוד**; אפס שינויים בתיקיית `app/` המורשת.
- **Zero-Bypass HITL:** שרתי `Tiingo MCP` ו-`Coupler.io MCP` מוגבלים ל-Read-Only allowlist בלבד; פעולת `ops_service_restart` נעולה כ-`CRITICAL` עם `ttl_seconds=600` ו-`allow_auto_approve=false`.
- **הגנת Prompt Injection:** כל תוכן חיצוני המגיע מחדשות שוק (`Tiingo`), מיילים (`webhook.gmail.received`) או תמלול קולי (`multimodal.py`) נעטף ב-`<untrusted_data>` דרך `guardrails.py`.
- **חיסכון בעלויות וביצועים:** Cache ב-Redis של `300s` לנתוני שוק (`market:tiingo:{symbol}`) ו-`60s` Debounce לאירועי Kafka למניעת סערת ריצות LLM.
- **תאימות לאחור מלאה:** כל `248` הטסטים הקיימים, `57` תרחישי ה-`Evals` ו-`13` תיקיות ה-Postman עוברים `100%` ללא שבירה, עם הרחבה ל-**67 תרחישי Evals** ותיקייה `14` ב-Postman.

## 5. מחוץ להיקף (Out of Scope)

- ביצוע פקודות מסחר או העברות כספים אוטומטיות מול ברוקרים/בנקים (המערכת מוגבלת לניטור, ניתוח והתראות בלבד).
- אישור אוטומטי של פעולות `CRITICAL` באמצעות קול בלבד ללא זיהוי מפורש של `action_id` וביטוי אישור.
- בניית Dashboard Web חדש (השליטה והתדריכים מתבצעים דרך Telegram, WhatsApp, Grafana ו-Postman/API).
