# Tasks — `smart-clipboard-relay`

- [ ] 1.1 צור `shared/schemas_clipboard.py` (`<= 85 LOC`), הוסף `TOPIC_CLIPBOARD_RELAYED` ל-`shared/events_topics.py` ו-`clipboard_relay` ל-`shared/rbac_matrix.py`.
- [ ] 1.2 צור `services/local_pc_bridge/clipboard_executors.py` (`<= 140 LOC`) ו-`clipboard_router.py` (`<= 60 LOC`), וחווט ב-`services/local_pc_bridge/main.py` (`<= 200 LOC`).
- [ ] 1.3 צור `services/notification_service/services/clipboard_commands.py` (`<= 165 LOC`) וחווט `/clip` ב-`command_router.py` (`<= 200 LOC`).
- [ ] 1.4 צור `services/mcp_server_service/tools_clipboard.py` (`<= 110 LOC`) ורשום ב-`tools_registry_phase24.py`.
- [ ] 1.5 צור `tests/test_smart_clipboard_relay.py` (`<= 190 LOC`), עדכן ספירת `TOOL_REGISTRY` בבדיקות הקיימות, והרץ `openspec validate --all --strict`, `check_line_limits.py`, `ruff`, `pytest`, `evals --strict`.
- [ ] 1.6 ארכב את `smart-clipboard-relay` ועדכן שורת סיכום ב-`docs/STATE.md`.
