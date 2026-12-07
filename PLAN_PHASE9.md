# PLAN — תוכנית ביצוע מדורגת: שלב 9 (Finance Intelligence & Autonomous Platform)

- **ענף עבודה:** `feat/phase9-finance-markets-autonomous-platform`
- **מדיניות פיתוח (`AGENTS.md`):** Spec-First (`PRD_PHASE9.md`, `SPEC_PHASE9.md`, `PLAN_PHASE9.md`), תקרת `<=200` שורות לכל מודול Python חדש, אפס שינויים ב-`app/`, ו-`In-Memory Fallback` מלא לכל אינטגרציה חיצונית.

## שלב 9.1: תשתית סכמות, נושאי Kafka ומחברי Finance MCP (ימים 1–3)

- [ ] יצירת `shared/schemas_phase9.py` (`<=170` שורות) עם `MarketQuote`, `CashflowVarianceReport`, `HitlFeedbackDistillation`, `VoiceBriefingPayload` ו-`OpsRestartRequest`.
- [ ] עדכון `shared/events.py` עם 4 נושאי ה-Kafka החדשים (`market.threshold.breached`, `finance.cashflow.anomaly`, `hitl.feedback.distilled`, `ops.voice.briefing.ready`) ועדכון `ALL_TOPICS` ל-`26` נושאים.
- [ ] יצירת `services/ops_agent_service/mcp_connectors_finance.py` (`<=180` שורות) לחיבור Read-Only ל-`Tiingo MCP` ו-`Coupler.io MCP` עם Redis Cache (`300s` TTL) ו-In-Memory Fallback.
- [ ] חיבור `FinanceMCPBundle` ל-`services/ops_agent_service/mcp_connectors.py`.
- [ ] יצירת `services/mcp_server_service/tools_finance.py` (`<=170` שורות) עם `get_market_snapshot`, `get_fx_rate_ils` ו-`analyze_cashflow_variance`, ורישומם ב-`tools_registry.py` (`24` כלי MCP סה"כ).
- [ ] כתיבת בדיקות `tests/test_phase9_finance_mcp.py` (כולל Cache hit/miss, Read-Only allowlist ו-Fallback).

## שלב 9.2: סוכני שוק ותזרים + עבודות Cron פיננסיות (ימים 4–6)

- [ ] יצירת `services/ops_agent_service/agents_finance_markets.py` (`<=185` שורות) עם `MarketAndPortfolioWatcherAgent` ו-`ExpenseAndCashflowAnalystAgent`.
- [ ] רישום 2 הסוכנים החדשים ב-`services/ops_agent_service/agents.py` (`29` סוכנים סה"כ) וב-`shared/rbac.py`.
- [ ] יצירת `services/scheduler_service/phase9_jobs.py` (`<=165` שורות) עם `market_watch_30m` ו-`weekly_cashflow_audit` וחיבורם ל-`services/scheduler_service/services/runner.py`.
- [ ] עדכון `services/hitl_service/policies.yaml` ויצירת `services/hitl_service/handlers_phase9.py` (`<=165` שורות) עבור `market_alert_rule_update` ו-`finance_budget_adjustment`.
- [ ] כתיבת בדיקות `tests/test_phase9_finance_agents.py` (חציית סף `USD/ILS`, סטיית תקציב `>15%` והפקדת פעולה ב-`HITL`).

## שלב 9.3: Self-Improving HITL Loop ו-Event-Driven Kafka Swarms (ימים 7–10)

- [ ] יצירת `services/audit_service/hitl_feedback.py` (`<=180` שורות) המאזין ל-`hitl.action.decided`, מסמן `eval_candidate=true` ב-`MongoDB 7` על כל `rejected` או `edited`, מריץ Counterfactual Replay ומפרסם `hitl.feedback.distilled`.
- [ ] חיבור הצרכן ב-`services/ops_agent_service/learned_memory.py` להפיכת `hitl.feedback.distilled` להצעת `save_learning` הממתינה לאישור `HITL` (`MEDIUM`).
- [ ] יצירת `services/ops_agent_service/event_swarm_router.py` (`<=175` שורות) המאזין לאירועי Kafka חיים (`webhook.gmail.received`, `webhook.github.received`, `market.threshold.breached`, `finance.cashflow.anomaly`) עם Redis Debounce (`60s`) ועטיפת `<untrusted_data>`.
- [ ] כתיבת בדיקות `tests/test_phase9_self_improving_and_swarms.py` (אימות לולאת Reject -> Eval Candidate -> HITL Learning, ובדיקת Debounce של אירועים כפולים).

## שלב 9.4: Voice-First Daily Briefing ו-24/7 Mobile Ops Control (ימים 11–13)

- [ ] יצירת `services/notification_service/services/voice_briefing.py` (`<=180` שורות) המרכיב תדריך בוקר קולי בעברית (`Tomorrow.io` + Calendar + GitHub PRs + `USD/ILS` + `HITL` פתוחים) ומפענח תשובות קוליות לאישור `HITL` עם אכיפת אבטחה ל-`HIGH`/`CRITICAL`.
- [ ] הוספת עבודת `morning_voice_briefing_0730` ל-`services/scheduler_service/phase9_jobs.py` (פרסום `ops.voice.briefing.ready`).
- [ ] יצירת `services/notification_service/services/ops_commands.py` (`<=175` שורות) לפקודות טלגרם `/ops status`, `/ops cost`, `/ops market` ו-`/ops restart <service>` וחיבור ל-`command_router.py`.
- [ ] מימוש `ops_service_restart` ב-`services/hitl_service/handlers_phase9.py` כ-`CRITICAL` HITL (`allow_auto_approve=false`, `admin` RBAC בלבד, Allowlist לשמות שירותים).
- [ ] כתיבת בדיקות `tests/test_phase9_voice_and_mobile_ops.py` (תדריך קולי, חסימת `viewer`/`developer` ב-`/ops restart`, ואכיפת `CRITICAL` HITL).

## שלב 9.5: Observability, Postman, Evals ואימות סופי (ימים 14–15)

- [ ] עדכון `.env.example`, `docker-compose.yml` ו-`infra/k8s/base/configmap.yaml` עם משתני הסביבה של שלב 9.
- [ ] הוספת פאנלים ב-`infra/grafana/provisioning/dashboards/ops_crew_overview.json` וכללי התראה ב-`infra/prometheus/alert_rules.yml` (Market Alerts, Swarm Debounce Rate, HITL Reject-to-Learn Rate, Voice Briefing Latency).
- [ ] הוספת תיקייה `14 - Finance, Markets & Autonomous Platform (Phase 9)` לאוסף ה-Postman.
- [ ] הרחבת `evals/datasets/` ב-**10 תרחישים דטרמיניסטיים חדשים** (סה"כ **67 תרחישי Evals** — מעבר `100%` ב-`--strict`).
- [ ] בדיקת תקרת `<=200` שורות לכל הקבצים החדשים, עדכון `STATE.md`, `PRD.md`, `SPEC.md`, `PLAN.md` ו-`README.md`, והרצת שער האימות המחייב (`AGENTS.md`):

```bash
cmd /c uvx ruff check .
cmd /c uv run --with-requirements requirements.txt pytest tests/ -v
cmd /c uv run --with-requirements requirements.txt python -m evals.runner --mode deterministic --strict
cmd /c docker compose config -q
```
