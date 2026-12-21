# AGENTS.md — הנחיות גלובליות לסוכני פיתוח (`devworkspace-ops-crew`)

## 1. עקרון Spec-Driven Development (OpenSpec) & Governance
- **מערכת ה-SDD הרשמית (`openspec/`):** כל פיצ'ר חדש או שינוי ארכיטקטוני מנוהל דרך **OpenSpec** (`openspec/changes/<change-name>/` ← מיזוג ל-`openspec/specs/` בעת archive), לפי ההגדרות ב-`openspec/config.yaml`.
- **מניעת Context Bloat:** בכל משימה טען ל-Context את `AGENTS.md`, `openspec/config.yaml`, ואת תיקיית השינוי הפעילה ב-`openspec/changes/<change-name>/` בלבד. המסמכים הגלובליים (`docs/PRD.md`, `docs/SPEC.md`, `docs/PLAN.md`) משמשים כתיעוד-על לעיון נקודתי בלבד.
- **שער אישור קשיח (Human Gate):** התחל עם `/openspec-propose` (או `/openspec-explore`), עצור לאחר יצירת ה-proposal / specs / design / tasks, והמתן לאישור מפורש מהמשתמש לפני יצירה או עריכה של קובצי קוד.
- **אימות וסגירה:** בסיום המימוש, אמת מול `openspec validate`, הרץ את פקודות האימות בסעיף 5, העבר את השינוי ל-archive (`openspec/specs/`), ועדכן שורת סיכום תמציתית ב-`docs/STATE.md`.
- אל תשבור חוזי API קיימים, אל תפגע בקובצי הבדיקות הקיימים ב-`tests/`, ואל תדרוס תיקיות Postman קיימות.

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

## 6. שער סיום פיצ'ר אוטומטי והעלאה ל-GitHub (`Context7` + `CodeRabbit` + `CI` → `PR`)
בכל פעם שמסתיים פיצ'ר או תיקון מהותי, הסוכן מבצע אוטומטית את השלבים הבאים ברצף (ללא דחיפה ישירה ל-`main`):
1. **אימות תיעוד ו-API עם `Context7`**: שליפת תיעוד עדכני (`resolve-library-id` → `query-docs`) עבור כל ספרייה או `SDK` ששונו או נוספו, מול הגרסאות ב-`requirements.txt` (או בקובצי התלויות של המודול), ותיקון שימושים מיושנים או שגויים.
2. **ביקורת קוד ואבטחה עם `CodeRabbit`**:
   - מקומית לפני דחיפה: אם ה-CLI של `coderabbit` מותקן ומאומת ב-`PATH`, מריצים `coderabbit review --agent` על ה-diff של הענף ומתקנים ממצאי `critical` / `major` (אם ה-CLI אינו זמין, מציינים זאת במפורש ומסתמכים על ביקורת ה-PR המרוחקת של `CodeRabbit` ב-GitHub).
   - ב-GitHub לאחר פתיחת ה-PR: ה-workflow ב-`.github/workflows/coderabbit-auto-review.yml` מפרסם אוטומטית `@coderabbitai full review` על כל PR שאינו טיוטה (`opened` / `reopened` / `ready_for_review`). לאחר דחיפת תיקון גדולה ניתן להגיב `@coderabbitai review`.
   - קובץ `.coderabbit.yaml` נוצר או מתעדכן רק דרך ה-CLI הרשמי (`coderabbit config`), ולא בעריכת YAML ידנית.
3. **שער אימות וסודות מקומי**:
   - הרצת כל פקודות סעיף 5 וכן `python scripts/check_line_limits.py` (תקרת 200 שורות שנאכפת ב-`.github/workflows/ci.yml`).
   - סריקת `git status` ו-`git diff` כדי לוודא שאין `.env`, `secrets/`, מפתחות API, אסימונים או שינויים מחוץ להיקף המשימה.
4. **העלאה אוטומטית ל-GitHub דרך ענף פיצ'ר ו-PR**:
   - יצירת ענף ייעודי (`feat/...`, `fix/...`, `chore/...`, `docs/...`) מתוך `origin/main` המעודכן (אין לבצע push ישיר או force-push ל-`main` / `master` / `develop`).
   - קומיט בפורמט `Conventional Commits` (כותרת בצורת ציווי עד 72 תווים), דחיפה ל-`origin`, ופתיחת Pull Request הכולל `Summary`, `Key Changes`, `Verification` ו-`Related Issues`.
   - מעקב אחר `ci.yml` וביקורת `CodeRabbit` ב-PR; ממצאים משמעותיים פתוחים מתוקנים בענף ונשלחים בעדכון ל-PR.
