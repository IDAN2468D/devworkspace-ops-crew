# Tasks — `smart-receipt-to-budget-sync`

- [x] 1.1 צור `shared/schemas_receipt_budget.py` (`<= 85 LOC`), הוסף `TOPIC_RECEIPT_BUDGET_SYNCED` ל-`shared/events_topics.py` ו-`receipt_budget_sync` ל-`shared/rbac_matrix.py`.
  - Verification: `cmd /c uvx ruff check shared/`
- [x] 1.2 צור `services/document_ingestion_service/budget_sync.py` (`<= 160 LOC`) וחווט `GET /documents/budget/summary` ב-`services/document_ingestion_service/main.py` (`<= 200 LOC`).
  - Verification: `cmd /c python scripts/check_line_limits.py`
- [x] 1.3 צור `services/notification_service/services/budget_commands.py` (`<= 115 LOC`) וחווט `/budget` תוך שמירת `command_router.py <= 200 LOC`.
  - Verification: `cmd /c uvx ruff check services/notification_service/`
- [x] 1.4 צור `services/mcp_server_service/tools_receipt_budget.py` (`<= 95 LOC`) ורשום ב-`tools_registry_phase26.py`.
  - Verification: `cmd /c uvx ruff check services/mcp_server_service/`
- [x] 1.5 צור `tests/test_smart_receipt_budget_sync.py` (`<= 180 LOC`), עדכן ספירת `TOOL_REGISTRY`, והרץ `openspec validate --all --strict`, `ruff`, `pytest`, `evals`.
  - Verification: `cmd /c uv run --with-requirements requirements.txt pytest tests/test_smart_receipt_budget_sync.py -v`
- [x] 1.6 ארכב את `smart-receipt-to-budget-sync` ועדכן שורת סיכום ב-`docs/STATE.md`.
