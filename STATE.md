# STATE — מצב פרויקט נוכחי (`devworkspace-ops-crew`)

- **ענף פעיל:** `feat/guardrails-mcp-evals-k8s`
- **תאריך עדכון אחרון:** `2026-11-29`
- **סטטוס כללי:** ✅ כל 5 השלבים (שלב 0 עד שלב 4) הושלמו ואומתו בהצלחה!

## מיפוי שימושים בתיקיית `app/` (מונולית מורשת)
| קובץ תלוי | שימוש ב-`app/` | סטטוס |
| :--- | :--- | :--- |
| `Dockerfile` (שורש) | `uvicorn app.main:app` | מורשה — ייצור רץ מ-`services/*/Dockerfile` ב-`docker-compose.yml` וב-`infra/k8s/` |
| `tests/conftest.py` | Fixtures ל-`app.{auth,db,hitl,main,rag,tools}` | נשמר לתאימות לאחור (NFR) עם `USE_REAL_MCP=false` מבודד |
| `tests/test_api.py`, `tests/test_auth.py`, `tests/test_hitl.py`, `tests/test_rag.py` | בדיקות מונולית קיימות | עוברות 100% ללא שבירה |
| 9 קובצי בדיקות המיקרוסרוויסים (`tests/test_*.py`) | בדיקות `services/`, `shared/` ו-`evals/` | מקור האמת המרכזי |

## סטטוס שלבים
- [x] שלב 0: מסמכי ממשל (`AGENTS.md`, `PRD.md`, `SPEC.md`, `PLAN.md`, `STATE.md`) ומיפוי `app/`
- [x] שלב 1: Guardrails (`guardrails.py`), Context Engineering (`context_manager.py`), Telemetry (`telemetry.py`) ומדדי Prometheus
- [x] שלב 2: Custom MCP Server (`services/mcp_server_service/`), חיבור ל-Gateway/Compose/Prometheus ותיקייה 10 ב-Postman
- [x] שלב 3: Agents Evaluation (`evals/` — 30 תרחישים) + CI Evals Gate + אכיפת תקרת 200 שורות
- [x] שלב 4: ארכיטקטורת Kubernetes מלאה עם Kustomize (`infra/k8s/{base,overlays/local,overlays/prod,scripts}` — כל 9 השירותים + PostgreSQL/Redis/Kafka/ES/Prometheus/Grafana + HPA/PDB/NetworkPolicy), CD Workflow (`.github/workflows/cd.yml`) ו-`README.md`
