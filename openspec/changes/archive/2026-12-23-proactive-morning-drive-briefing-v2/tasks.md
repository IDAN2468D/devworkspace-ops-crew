# Tasks — `proactive-morning-drive-briefing-v2`

## 1. סכמות משותפות, Kafka ו-RBAC (`shared/`)
- [x] 1.1 צור את `shared/schemas_briefing_v2.py` (`<= 90 LOC`) עם `BriefingMode`, `BriefingSection`, `ProactiveBriefingReport`.
  - **אימות:** `cmd /c uvx ruff check shared/schemas_briefing_v2.py`
- [x] 1.2 הוסף `TOPIC_BRIEFING_V2_GENERATED = "briefing.v2.generated"` ל-`shared/events_topics.py` ו-`generate_proactive_briefing` ל-`shared/rbac_matrix.py`.
  - **אימות:** `cmd /c python scripts/check_line_limits.py`

## 2. אגרגטור ופקודת `/briefing` (`services/notification_service/`)
- [x] 2.1 צור את `services/notification_service/services/briefing_v2_aggregator.py` (`<= 180 LOC`) עם איסוף מקבילי Read-Only (`morning`/`drive`), בידוד תקלות (`degraded_sources`), סניטציית `<untrusted_data>`, ו-`voice_script_he`.
  - **אימות:** `cmd /c uvx ruff check services/notification_service/services/briefing_v2_aggregator.py`
- [x] 2.2 צור את `services/notification_service/services/briefing_v2_commands.py` (`<= 160 LOC`) המממש `/briefing [morning | drive] [voice]`, עיצוב RTL, אופציית Voice ופרסום `briefing.v2.generated`.
  - **אימות:** `cmd /c uvx ruff check services/notification_service/services/briefing_v2_commands.py`
- [x] 2.3 חווט `/briefing` ב-`services/notification_service/services/command_router.py` תוך שמירה קפדנית על `<= 200 LOC`.
  - **אימות:** `cmd /c python scripts/check_line_limits.py`

## 3. כלי MCP Read-Only #52 (`services/mcp_server_service/`)
- [x] 3.1 צור את `services/mcp_server_service/tools_briefing_v2.py` (`<= 90 LOC`) ורשום `generate_proactive_briefing` ב-`tools_registry_phase24.py` (`51 -> 52`).
  - **אימות:** `cmd /c uvx ruff check services/mcp_server_service/tools_briefing_v2.py services/mcp_server_service/tools_registry_phase24.py`

## 4. בדיקות ואימות מלא
- [x] 4.1 צור את `tests/test_briefing_v2.py` (`<= 190 LOC`) ועדכן ספירת `TOOL_REGISTRY` (`51 -> 52`) בבדיקות הקיימות.
  - **אימות:** `cmd /c uv run --with-requirements requirements.txt pytest tests/test_briefing_v2.py -v`
- [x] 4.2 הרץ את כלל שערי האימות וודא `0` שגיאות ו-`0` עריכות ב-`app/`:
  - `cmd /c openspec validate --all --strict`
  - `cmd /c python scripts/check_line_limits.py`
  - `cmd /c uvx ruff check .`
  - `cmd /c uv run --with-requirements requirements.txt pytest tests/ -q`
  - `cmd /c uv run --with-requirements requirements.txt python -m evals.runner --mode deterministic --strict`
  - `cmd /c docker compose config -q`

## 5. סגירה וארכיון
- [x] 5.1 ארכב את השינוי `openspec archive proactive-morning-drive-briefing-v2` ועדכן שורת סיכום ב-`docs/STATE.md`.
