# Tasks — `pc-health-watchdog-alerts`

- [x] 1.1 צור `shared/schemas_pc_watchdog.py` (`<= 85 LOC`), הוסף `TOPIC_PC_HEALTH_ALERT` ל-`shared/events_topics.py` ו-`pc_health_watchdog` ל-`shared/rbac_matrix.py`.
- [x] 1.2 צור `services/local_pc_bridge/health_watchdog_router.py` (`<= 75 LOC`) וחווט ב-`services/local_pc_bridge/main.py` (`<= 200 LOC`).
- [x] 1.3 צור `services/scheduler_service/pc_health_watchdog.py` (`<= 155 LOC`) עם הערכת ספים, `online/offline` state ו-cooldown של `900s`.
- [x] 1.4 צור `services/mcp_server_service/tools_pc_watchdog.py` (`<= 100 LOC`) ורשום ב-`tools_registry_phase25.py`.
- [x] 1.5 צור `tests/test_pc_health_watchdog.py` (`<= 180 LOC`), עדכן ספירת `TOOL_REGISTRY`, והרץ `openspec validate --all --strict`, `scripts/check_line_limits.py`, `ruff`, `pytest`.
- [x] 1.6 ארכב את `pc-health-watchdog-alerts` ועדכן שורת סיכום ב-`docs/STATE.md`.
