# Tasks — `autonomous-pr-spec-drift-reviewer`

- [ ] 1.1 צור `shared/schemas_pr_review.py` (`<= 80 LOC`) ורשום `review_pr_spec_drift` ב-`shared/rbac_matrix.py`.
- [ ] 1.2 צור `services/scheduler_service/pr_drift_reviewer.py` (`<= 165 LOC`) ושלב ב-`github_pr_watcher.py`.
- [ ] 1.3 צור `services/mcp_server_service/tools_pr_reviewer.py` (`<= 95 LOC`) ורשום ב-`tools_registry_phase24.py`.
- [ ] 1.4 צור `services/notification_service/services/pr_review_commands.py` (`<= 130 LOC`) וחווט `/pr` תוך שמירה על `<= 200 LOC`.
- [ ] 1.5 צור `tests/test_pr_spec_drift_reviewer.py` (`<= 185 LOC`), עדכן ספירת `TOOL_REGISTRY`, והרץ `openspec validate --all --strict`, `check_line_limits.py`, `ruff`, `pytest`, `evals --strict`.
- [ ] 1.6 ארכב את `autonomous-pr-spec-drift-reviewer` ועדכן שורת סיכום ב-`docs/STATE.md`.
