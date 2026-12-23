# Tasks — `command-center-live-sse-hitl`

- [x] 1.1 צור `services/api_gateway/command_center_sse.py` (`<= 150 LOC`) וחווט ב-`services/api_gateway/main.py` (`<= 200 LOC`).
- [x] 1.2 צור `web/control-plane/command_center_live.js` (`<= 190 LOC`) ועדכן `index.html` ו-`styles.css` (תוך שמירה על `command_center.js <= 200 LOC`).
- [x] 1.3 צור `services/mcp_server_service/tools_command_center.py` (`<= 95 LOC`), רשום ב-`tools_registry_phase25.py` וב-`shared/rbac_matrix.py`.
- [x] 1.4 צור `tests/test_command_center_live_sse_hitl.py` (`<= 180 LOC`), עדכן ספירת `TOOL_REGISTRY`, והרץ `openspec validate --all --strict`, `scripts/check_line_limits.py`, `ruff`, `pytest`.
- [x] 1.5 ארכב את `command-center-live-sse-hitl` ועדכן שורת סיכום ב-`docs/STATE.md`.
