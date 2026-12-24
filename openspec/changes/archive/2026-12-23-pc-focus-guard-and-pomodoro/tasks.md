# Tasks — `pc-focus-guard-and-pomodoro`

- [x] 1.1 צור `shared/schemas_pc_focus.py` (`<= 80 LOC`), הוסף `TOPIC_PC_FOCUS_SESSION` ל-`shared/events_topics.py` ו-`pc_focus_session` ל-`shared/rbac_matrix.py`.
  - Verification: `cmd /c uvx ruff check shared/`
- [x] 1.2 צור `services/local_pc_bridge/focus_guard_router.py` (`<= 140 LOC`) וחווט ב-`services/local_pc_bridge/main.py` (`<= 200 LOC`).
  - Verification: `cmd /c python scripts/check_line_limits.py`
- [x] 1.3 צור `services/notification_service/services/focus_commands.py` (`<= 135 LOC`) וחווט פקודת `/focus` תוך שמירת `command_router.py <= 200 LOC`.
  - Verification: `cmd /c uvx ruff check services/notification_service/`
- [x] 1.4 צור `services/mcp_server_service/tools_pc_focus.py` (`<= 95 LOC`) ורשום ב-`tools_registry_phase26.py`.
  - Verification: `cmd /c uvx ruff check services/mcp_server_service/`
- [x] 1.5 צור `tests/test_pc_focus_guard.py` (`<= 180 LOC`), עדכן ספירת `TOOL_REGISTRY`, והרץ `openspec validate --all --strict`, `ruff`, `pytest`, `evals`.
  - Verification: `cmd /c uv run --with-requirements requirements.txt pytest tests/test_pc_focus_guard.py -v`
- [x] 1.6 ארכב את `pc-focus-guard-and-pomodoro` ועדכן שורת סיכום ב-`docs/STATE.md`.
