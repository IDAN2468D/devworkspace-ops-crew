# Tasks — `pc-live-vision-debugger`

- [x] 1.1 צור `shared/schemas_vision_debug.py` (`<= 80 LOC`), הוסף `TOPIC_PC_VISION_DIAGNOSED` ל-`shared/events_topics.py` ו-`pc_vision_debug` ל-`shared/rbac_matrix.py`.
- [x] 1.2 הוסף `is_sensitive_window_title` ל-`services/local_pc_bridge/security_guard.py` (`<= 200 LOC`).
- [x] 1.3 צור `services/ops_agent_service/agents_vision_debug.py` (`<= 160 LOC`) וחווט זיהוי NL ב-`services/ops_agent_service/routers/ops_run_helpers.py`.
- [x] 1.4 צור `services/mcp_server_service/tools_vision_debug.py` (`<= 110 LOC`) ורשום ב-`tools_registry_phase25.py`.
- [x] 1.5 צור `tests/test_pc_live_vision_debugger.py` (`<= 180 LOC`), עדכן ספירת `TOOL_REGISTRY`, והרץ `openspec validate --all --strict`, `scripts/check_line_limits.py`, `ruff`, `pytest`.
- [x] 1.6 ארכב את `pc-live-vision-debugger` ועדכן שורת סיכום ב-`docs/STATE.md`.
