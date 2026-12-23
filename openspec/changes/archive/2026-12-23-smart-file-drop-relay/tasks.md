# Tasks — `smart-file-drop-relay`

- [x] 1.1 צור `shared/schemas_file_relay.py` (`<= 90 LOC`), הוסף `TOPIC_FILE_RELAYED` ל-`shared/events_topics.py` ו-`file_drop_relay` ל-`shared/rbac_matrix.py`.
- [x] 1.2 צור `services/local_pc_bridge/file_relay_executors.py` (`<= 155 LOC`) ו-`file_relay_router.py` (`<= 65 LOC`), וחווט ב-`services/local_pc_bridge/main.py` (`<= 200 LOC`).
- [x] 1.3 צור `services/notification_service/services/file_relay_commands.py` (`<= 155 LOC`) וחווט `/drop` ב-`command_router.py` (`<= 200 LOC`).
- [x] 1.4 צור `services/mcp_server_service/tools_file_relay.py` (`<= 105 LOC`) ורשום ב-`tools_registry_phase25.py`.
- [x] 1.5 צור `tests/test_smart_file_drop_relay.py` (`<= 185 LOC`), עדכן ספירת `TOOL_REGISTRY`, והרץ `openspec validate --all --strict`, `scripts/check_line_limits.py`, `ruff`, `pytest`.
- [x] 1.6 ארכב את `smart-file-drop-relay` ועדכן שורת סיכום ב-`docs/STATE.md`.
