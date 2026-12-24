# Tasks — `daily-memory-digest-and-conflict-inbox`

- [x] 1.1 צור `shared/schemas_memory_conflicts.py` (`<= 80 LOC`), הוסף `TOPIC_MEMORY_CONFLICT_RESOLVED` ל-`shared/events_topics.py` ו-`memory_conflict_review` ל-`shared/rbac_matrix.py`.
  - Verification: `cmd /c uvx ruff check shared/`
- [x] 1.2 צור `services/memory_consolidation_service/conflict_inbox.py` (`<= 150 LOC`) וחווט ב-`services/memory_consolidation_service/main.py` (`<= 200 LOC`).
  - Verification: `cmd /c python scripts/check_line_limits.py`
- [x] 1.3 הרחב `services/notification_service/services/memory_commands.py` (`<= 200 LOC`) עבור `/memory conflicts`, וצור `web/control-plane/memory_conflicts.js` (`<= 140 LOC`, DOM-only).
  - Verification: `cmd /c uvx ruff check services/notification_service/`
- [x] 1.4 צור `services/mcp_server_service/tools_memory_conflicts.py` (`<= 95 LOC`) ורשום ב-`tools_registry_phase26.py`.
  - Verification: `cmd /c uvx ruff check services/mcp_server_service/`
- [x] 1.5 צור `tests/test_memory_conflict_inbox.py` (`<= 180 LOC`), עדכן ספירת `TOOL_REGISTRY`, והרץ `openspec validate --all --strict`, `ruff`, `pytest`, `evals`.
  - Verification: `cmd /c uv run --with-requirements requirements.txt pytest tests/test_memory_conflict_inbox.py -v`
- [x] 1.6 ארכב את `daily-memory-digest-and-conflict-inbox` ועדכן שורת סיכום ב-`docs/STATE.md`.
