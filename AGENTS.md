# AGENTS.md — הנחיות גלובליות לסוכני פיתוח (`devworkspace-ops-crew`)

## 1. עקרון Spec-First & Governance
- לפני כל שינוי ארכיטקטוני או פיצ'ר חדש, קרא ועדכן את `docs/PRD.md`, `docs/SPEC.md`, `docs/PLAN.md` ו-`docs/STATE.md`.
- אל תשבור חוזי API קיימים, אל תפגע ב-11 קובצי הבדיקות הקיימים ב-`tests/`, ואל תדרוס תיקיות Postman קיימות.

## 2. תקרת גודל קבצים ומודולריות (200-Line Ceiling)
- כל מודול Python חדש תחת `services/ops_agent_service/{guardrails,context_manager,telemetry}.py`, `services/mcp_server_service/*.py` ו-`evals/*.py` חייב להישאר **עד 200 שורות קוד**.
- הפרד אחריות ברורה: הגדרות ב-`config.py`, לוגיקה עסקית במודולים ייעודיים, וחשיפת HTTP/MCP ב-`main.py` או `server.py`.

## 3. אבטחת סוכנים, Guardrails ו-HITL Gate
- **Pre-LLM Input Guard**: חסימת Prompt Injection / Jailbreak, מיסוך PII/סודות והגבלת אורך קלט לפני כל קריאת LLM.
- **Pre-Tool Policy Guard**: אימות הרשאות כלים לפי תפקיד סוכן (`OpsSupervisor` מול `FastOpsAgent`), וניתוב פעולות משנות-מצב דרך `hitl-service`.
- **Post-LLM Output Guard**: חסימת דליפת System Prompt, מפתחות סביבה ו-PII בפלט.
- **Read-Only DB Guard**: שאילתות PostgreSQL דרך ה-MCP Server מותרות ל-`SELECT` בלבד עם `LIMIT` כפוי ו-Timeout קשיח.
- **לעולם אל תעלה סודות ל-Git**: קבצי `.env` ותיקיית `secrets/` אסורים ל-commit.

## 4. מיפוי `app/` (מונולית מורשת) מול `services/` (ארכיטקטורת מיקרוסרוויסים)
- ארכיטקטורת הפרודקשן היא **9 מיקרוסרוויסים** תחת `services/` + `shared/`.
- תיקיית `app/` נשמרת לצורך תאימות לאחור של 4 קובצי בדיקות ישנים (`tests/test_api.py`, `tests/test_auth.py`, `tests/test_hitl.py`, `tests/test_rag.py`) ו-`Dockerfile` השורשי — **אין להוסיף פיצ'רים חדשים ל-`app/`**.

## 5. פקודות אימות חובה לפני Commit / PR (Windows / CI)
```bash
cmd /c uvx ruff check .
cmd /c uv run --with-requirements requirements.txt pytest tests/ -v
cmd /c uv run --with-requirements requirements.txt python -m evals.runner --mode deterministic --strict
cmd /c docker compose config -q
```
