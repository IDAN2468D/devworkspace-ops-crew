# Tasks — `control-plane-live-command-center`

- [ ] 1.1 צור `services/api_gateway/command_center_router.py` (`<= 175 LOC`) וחווט ב-`services/api_gateway/main.py` (`<= 200 LOC`).
- [ ] 1.2 צור `web/control-plane/command_center.js` (`<= 195 LOC`, ללא `innerHTML`), ועדכן `web/control-plane/index.html` ו-`styles.css`.
- [ ] 1.3 צור `tests/test_control_plane_command_center.py` (`<= 185 LOC`) המכסה status, offline fallback, HITL RBAC ו-briefing.
- [ ] 1.4 הרץ `openspec validate --all --strict`, `check_line_limits.py`, `ruff`, `pytest`, `evals --strict`, ו-`docker compose config -q`.
- [ ] 1.5 ארכב את `control-plane-live-command-center` ועדכן שורת סיכום ב-`docs/STATE.md`.
