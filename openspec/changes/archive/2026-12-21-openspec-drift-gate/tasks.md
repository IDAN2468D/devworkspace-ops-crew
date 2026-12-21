# Tasks — `openspec-drift-gate`

## 1. מימוש כלי MCP (`services/mcp_server_service/`)
- [x] 1.1 צור את `services/mcp_server_service/tools_openspec_drift.py` (`<= 160 LOC`) עם אימות `change_name`, חסימת Path Traversal, זיהוי הפרות `app/` ו-`.env`/`secrets/`, ובדיקת קיום `proposal.md` ו-`specs/*/spec.md` תחת `openspec/changes/`.
  - **אימות:** `cmd /c uvx ruff check services/mcp_server_service/tools_openspec_drift.py`
- [x] 1.2 צור את `services/mcp_server_service/tools_registry_phase24.py` (`<= 60 LOC`) ורשום בו את `check_openspec_drift` (`required_roles=("viewer", "developer", "admin")`), וחבר אותו ב-`tools_registry_phase23.py` (או `tools_registry_phase22.py`) כך שסך הכלים יעלה מ-`49` ל-`50`.
  - **אימות:** `cmd /c python scripts/check_line_limits.py`

## 2. חיבור ל-`SpecDriftAndDocsAgent` (`services/ops_agent_service/`)
- [x] 2.1 צור את `services/ops_agent_service/openspec_drift_bridge.py` (`<= 120 LOC`) שממיר פלט של `check_openspec_drift` לקריאת `SpecDriftAndDocsAgent.inspect_drift(...)` ו-`inspect_and_publish(...)`.
  - **אימות:** `cmd /c uvx ruff check services/ops_agent_service/openspec_drift_bridge.py`

## 3. בדיקות ואימות מלא (Tests & Verification Gate)
- [x] 3.1 צור את `tests/test_openspec_drift_gate.py` (`<= 190 LOC`) המכסה את כל 6 התרחישים ב-`specs/openspec-drift-gate/spec.md` (Happy path, `app/` violation, missing spec, path traversal, `.env`/secret guard, ו-`SpecDriftAndDocsAgent` bridge).
  - **אימות:** `cmd /c uv run --with-requirements requirements.txt pytest tests/test_openspec_drift_gate.py -v`
- [x] 3.2 עדכן בדיקות קיימות שבודקות ספירה קשיחה של `49` כלי MCP ל-`50`.
  - **אימות:** `cmd /c uv run --with-requirements requirements.txt pytest tests/ -v`
- [x] 3.3 הרץ את כלל שערי האימות של הפרויקט וודא `0` שגיאות ו-`0` שינויים ב-`app/`:
  - `openspec validate --all --strict`
  - `cmd /c uvx ruff check .`
  - `cmd /c uv run --with-requirements requirements.txt pytest tests/ -v`
  - `cmd /c uv run --with-requirements requirements.txt python -m evals.runner --mode deterministic --strict`
  - `cmd /c python scripts/check_line_limits.py`
  - `cmd /c docker compose config -q`

## 4. סגירה וארכיון (Archive & PR)
- [x] 4.1 הרץ `/openspec-archive` למיזוג המפרט אל `openspec/specs/openspec-drift-gate/spec.md` ועדכן שורת סיכום ב-`docs/STATE.md`.
