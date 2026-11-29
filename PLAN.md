# PLAN — תוכנית ביצוע מדורגת (`devworkspace-ops-crew`)

> כל פקודות הטרמינל מותאמות לסביבת Windows / Antigravity עם הקידומת `cmd /c`.

## שלב 0: יישור בסיס וניקוי כפילות `app/` (יום 1)
- [x] הוספת קובצי הממשל בשורש הפרויקט: `AGENTS.md`, `PRD.md`, `SPEC.md`, `PLAN.md`, `STATE.md`.
- [x] מיפוי שימושים בתיקיית `app/` בתוך `tests/` ו-`Dockerfile`, ושמירת תאימות לאחור מלאה.
- [x] אימות `pytest tests/ -v`.

## שלב 1: שכבת Guardrails ו-Context Engineering ב-`ops_agent_service` (ימים 2–3)
- [x] יצירת `services/ops_agent_service/guardrails.py` (עד 200 שורות) — Pre-LLM, Pre-Tool ו-Post-LLM.
- [x] יצירת `services/ops_agent_service/context_manager.py` (עד 200 שורות) — תקצוב חלון הקשר, דה-דופליקציה ומניעת Context Clash.
- [x] יצירת `services/ops_agent_service/telemetry.py` וחיבור מדדי טוקנים, עלויות וחסימות Guardrails ל-`shared/observability.py` ול-Prometheus.
- [x] שילוב השכבות בתוך `services/ops_agent_service/main.py`.
- [x] כתיבת `tests/test_guardrails_and_context.py`.

## שלב 2: הקמת Custom MCP Server וחיבורי Dev Lifecycle (ימים 4–6)
- [x] הקמת `services/mcp_server_service/` (`config.py`, `server.py`, `tools_ops.py`, `tools_dev.py`, `Dockerfile`, `requirements.txt`).
- [x] מימוש כלי MCP עבור: Hybrid Search, HITL Enqueue, Scheduler, Jira, PostgreSQL Read-Only ו-Pytest Runner + 3 Resources.
- [x] עדכון `services/ops_agent_service/mcp_connectors.py`, `docker-compose.yml`, `api_gateway`, `prometheus.yml` ותיקייה `10 - שרת MCP עצמאי` ב-Postman.
- [x] כתיבת `tests/test_mcp_server.py`.

## שלב 3: תשתית Agents Evaluation (Evals) וחיבור ל-CI (ימים 7–8)
- [x] בניית `evals/datasets/` עם 30 תרחישים (10 Tool Selection, 10 Guardrails Red-Team, 10 RAG Groundedness).
- [x] בניית `evals/runner.py`, `evals/scorers.py` ו-`evals/report.py` (כל קובץ עד 200 שורות).
- [x] עדכון `.github/workflows/ci.yml` להרצת `pytest`, שלב Deterministic Evals Gate ובדיקת תקרת 200 שורות בכל Push/PR.

## שלב 4: Kubernetes, CD ותיעוד סופי (ימים 9–10)
- [x] יצירת מניפסטים ב-`infra/k8s/` לכלל 9 השירותים (כולל Health Probes, Resource Limits, ConfigMap ו-Ingress).
- [x] הוספת `.github/workflows/cd.yml` לבניית תמונות Docker לכל 9 השירותים ואימות מניפסטים של K8s עם `kubeconform`.
- [x] עדכון `README.md` ועדכון `STATE.md`.
