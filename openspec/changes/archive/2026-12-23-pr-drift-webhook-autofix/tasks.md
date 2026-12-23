# Tasks — `pr-drift-webhook-autofix`

- [x] 1.1 צור `shared/schemas_pr_autofix.py` (`<= 85 LOC`), הוסף `TOPIC_PR_DRIFT_WEBHOOK_EVALUATED` ל-`shared/events_topics.py` ו-`pr_drift_autofix_suggest` ל-`shared/rbac_matrix.py`.
- [x] 1.2 צור `services/scheduler_service/pr_drift_autofix.py` (`<= 165 LOC`) וחווט ב-`services/api_gateway/webhooks_github.py` (`<= 200 LOC`) עם HMAC ו-SHA dedup.
- [x] 1.3 הרחב את `services/notification_service/services/pr_review_commands.py` עם `/pr autofix <pr_number>` וצור `services/mcp_server_service/tools_pr_autofix.py` + `tools_registry_phase25.py` (כולל עדכון `Dockerfile`).
- [x] 1.4 צור `tests/test_pr_drift_webhook_autofix.py` (`<= 180 LOC`), עדכן ספירת `TOOL_REGISTRY`, והרץ `openspec validate --all --strict`, `scripts/check_line_limits.py`, `ruff`, `pytest`.
- [x] 1.5 ארכב את `pr-drift-webhook-autofix` ועדכן שורת סיכום ב-`docs/STATE.md`.
