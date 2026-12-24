# Proposal — `agent-loop-and-dow-guard` (Phase 30B)

## Why
כיום קיים ב-`ops_agent_service` מנגנון `TokenBudgetEnforcer` (`budget_enforcer.py`) שאוכף תקרת טוקנים יומית ופר-ריצה, וכן Circuit Breaker למודלים ב-`model_router.py`. עם זאת, עדיין חסרה שכבת הגנה התנהגותית נגד **לולאות אינסופיות ו-Denial-of-Wallet (DoW)** (OWASP Agentic Top 10 — `ASI08: Cascading Failures`):
- סוכן שנתקע ב-Retry Loop וקורא שוב ושוב לאותו כלי MCP עם אותם פרמטרים בדיוק.
- לולאת Ping-Pong בין שני סוכנים (`A → B → A → B`) בריצות אוטונומיות או Cron ליליות.
- פגיעה ב-Prompt Caching (Cache-Busting) שגורמת לקפיצה חדה בעלות ה-USD של ריצה אחת לפני שתופסת תקרת הטוקנים היומית.

מטרת השינוי (**Phase 30B — MCP `#71` `agent_loop_dow_guard`**) היא להוסיף מנגנון `Loop & DoW Circuit Breaker` ברמת Session/Run שעוצר לולאות בזמן אמת, מבודד ריצות תקועות (`quarantined`), מדווח ל-Prometheus ולטלגרם, ומספק דוח "היכן נשרפו טוקנים" (Read-Only) ושחרור בידוד בשער HITL קשיח בלבד.

## What Changes
- **סכמות משותפות, Kafka ו-RBAC (`shared/`):**
  - יצירת `shared/schemas_phase30_loop_guard.py` (`<= 100 LOC`) עבור `LoopGuardEvent`, `LoopGuardDecision`, `SessionQuarantineState`, ו-`BurnReportSummary`.
  - הוספת שני נושאי Kafka ל-`shared/events_topics.py`:
    - `TOPIC_AGENT_LOOP_QUARANTINED = "agent.loop.quarantined"`
    - `TOPIC_AGENT_DOW_ALERT = "agent.dow.alert"`
  - רישום `agent_loop_dow_guard` ב-`shared/rbac_matrix.py` (`viewer` לקריאה בלבד ב-`inspect_session` ו-`weekly_burn_report`; `developer`/`admin` ל-`propose_quarantine_release`).
- **מנוע `Loop & DoW Guard` ב-`ops_agent_service` (`services/ops_agent_service/`):**
  - יצירת `services/ops_agent_service/loop_guard.py` (`<= 195 LOC`) המממש:
    - זיהוי קריאות כלי כפולות (חתימת `SHA-256` על `(tool_name, canonical_args)`, סף ברירת מחדל `3` חזרות).
    - זיהוי לולאות Ping-Pong בין סוכנים (`A → B → A → B`) ותקרת `max_turns` (`12` ברירת מחדל).
    - תקרת עלות `max_run_usd` (`$0.50` לאינטראקטיבי, `$0.25` ל-Cron אוטונומי) וזיהוי Cache-Busting (`cache_hit_ratio < 0.20` ב-`>= 4` תורות רצופים).
    - הכנסת הריצה ל-`quarantined`, עדכון מדדי Prometheus (`agent_loop_breaks_total`, `agent_dow_quarantines_total`), ופליטת אירוע Kafka `agent.loop.quarantined`.
  - חיווט קל ב-`services/ops_agent_service/config.py` עבור משתני הסביבה (`LOOP_GUARD_MAX_TURNS`, `LOOP_GUARD_MAX_IDENTICAL_CALLS`, `LOOP_GUARD_MAX_RUN_USD`, `LOOP_GUARD_CRON_MAX_USD`).
- **כלי MCP `#71`, HITL וטלגרם:**
  - יצירת `services/mcp_server_service/tools_loop_guard.py` (`<= 145 LOC`) ורישומו ב-`tools_registry_phase30.py` (`70 -> 71` כלי MCP).
  - הוספת מדיניות `agent_quarantine_release` ב-`services/hitl_service/policies.yaml` (`risk_level: HIGH`, `allow_auto_approve: false`, `ttl_seconds: 900`).
  - חיבור התראת `agent.loop.quarantined` ב-`services/notification_service/` לשליחת התראה מיידית בטלגרם.

## Capabilities
### New Capabilities
- `agent-loop-and-dow-guard`: זיהוי ובלימה אוטומטית של לולאות סוכנים/כלים, Ping-Pong, חריגת `max_run_usd` ו-Cache-Busting, בידוד ריצות (`quarantined`) עם התראת טלגרם, דוח שריפת עלויות Read-Only, ושחרור בידוד בשער HITL חובה דרך MCP `#71` (`agent_loop_dow_guard`).

## Non-Goals / Out of Scope
- **אין לגעת ב-`app/`** (המונולית המורשת קפואה לחלוטין).
- אין החלפה או שבירה של `budget_enforcer.py` הקיים — `loop_guard.py` משלים אותו ברמת לולאות, תורות ועלות USD פר-ריצה.
- אין שחרור אוטומטי של ריצה ב-`quarantined` ללא אישור HITL מפורש (`allow_auto_approve: false`).
- אין שינוי ב-`model_router.py` Circuit Breaker הקיים לספקי מודלים.

## Impact
- **שירותים מושפעים:** `shared/`, `services/ops_agent_service/`, `services/mcp_server_service/`, `services/hitl_service/`, `services/notification_service/`.
- **בדיקות והערכות:** `tests/test_phase30_loop_dow_guard.py` (`<= 195 LOC`) + תרחישי Eval דטרמיניסטיים ב-`evals/`.
