# Tasks — `local-dev-env-doctor-and-autofix`

- [x] 1.1 צור `shared/schemas_dev_doctor.py` (`<= 80 LOC`), הוסף `TOPIC_DEV_DOCTOR_REPORTED` ל-`shared/events_topics.py` ו-`dev_env_doctor` ל-`shared/rbac_matrix.py`.
  - Verification: `cmd /c uvx ruff check shared/`
- [x] 1.2 צור `services/local_pc_bridge/dev_doctor_router.py` (`<= 145 LOC`) וחווט ב-`services/local_pc_bridge/main.py` (`<= 200 LOC`).
  - Verification: `cmd /c python scripts/check_line_limits.py`
- [x] 1.3 צור `services/notification_service/services/doctor_commands.py` (`<= 115 LOC`) וחווט `/doctor` תוך שמירת `command_router.py <= 200 LOC`.
  - Verification: `cmd /c uvx ruff check services/notification_service/`
- [x] 1.4 צור `services/mcp_server_service/tools_dev_doctor.py` (`<= 100 LOC`) ורשום ב-`tools_registry_phase26.py`.
  - Verification: `cmd /c uvx ruff check services/mcp_server_service/`
- [x] 1.5 צור `tests/test_local_dev_env_doctor.py` (`<= 180 LOC`), עדכן ספירת `TOOL_REGISTRY`, והרץ `openspec validate --all --strict`, `ruff`, `pytest`, `evals`.
  - Verification: `cmd /c uv run --with-requirements requirements.txt pytest tests/test_local_dev_env_doctor.py -v`
- [x] 1.6 ארכב את `local-dev-env-doctor-and-autofix` ועדכן שורת סיכום ב-`docs/STATE.md`.
