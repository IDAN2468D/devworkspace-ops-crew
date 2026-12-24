# Tasks — `notebooklm-deep-research-bridge`

- [x] 1.1 צור `shared/schemas_phase28.py` (`<= 120 LOC`), הוסף `TOPIC_MCP_NOTEBOOKLM_QUERIED` ל-`shared/events_topics.py`, ורשום `notebooklm_research_query` ב-`shared/rbac_matrix.py`.
  - Verification: `cmd /c uvx ruff check shared/`
- [x] 1.2 הוסף מחבר Read-Only ל-NotebookLM עם `OFFLINE_FALLBACK` ב-`services/ops_agent_service/mcp_connectors_phase28.py` (`<= 180 LOC`).
  - Verification: `cmd /c uvx ruff check services/ops_agent_service/`
- [x] 1.3 צור `services/mcp_server_service/tools_notebooklm.py` (`<= 110 LOC`) ורשום כלי MCP `#66` ב-`tools_registry_phase28.py`.
  - Verification: `cmd /c python scripts/check_line_limits.py`
- [x] 1.4 חווט פקודת `/nb ask` ב-`services/notification_service/services/phase28_commands.py` (`<= 140 LOC`) וב-`command_router.py`.
  - Verification: `cmd /c uvx ruff check services/notification_service/`
- [x] 1.5 הוסף בדיקות יחידה ב-`tests/test_phase28_external_mcp_trio.py` ותרחיש Eval דטרמיניסטי, וארכב ב-`openspec/specs/`.
  - Verification: `cmd /c uv run --with-requirements requirements.txt pytest tests/test_phase28_external_mcp_trio.py -v`
