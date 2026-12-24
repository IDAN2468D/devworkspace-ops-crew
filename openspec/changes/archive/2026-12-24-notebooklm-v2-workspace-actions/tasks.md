# Tasks — `notebooklm-v2-workspace-actions`

- [x] 1.1 צור `shared/schemas_notebooklm_v2.py` (`<= 95 LOC`), הוסף `TOPIC_MCP_NOTEBOOKLM_ACTION_REQUESTED` ל-`shared/events_topics.py`, ורשום `notebooklm_workspace_actions` ב-`shared/rbac_matrix.py`.
  - Verification: `cmd /c uvx ruff check shared/`
- [x] 1.2 צור `services/ops_agent_service/notebooklm_v2_connector.py` (`<= 175 LOC`) הכולל `list` (Read-Only) ו-`add_source`/`audio`/`note` (HITL-gated + `https://` + PII redaction + `OFFLINE_FALLBACK`).
  - Verification: `cmd /c uvx ruff check services/ops_agent_service/`
- [x] 1.3 הוסף 3 מדיניות HITL (`notebooklm_add_source`, `notebooklm_generate_audio`, `notebooklm_save_note` עם `allow_auto_approve: false`) ב-`services/hitl_service/policies.yaml`.
  - Verification: `cmd /c uvx ruff check services/hitl_service/`
- [x] 1.4 צור `services/mcp_server_service/tools_notebooklm_v2.py` (`<= 125 LOC`) ו-`tools_registry_phase29.py` (`<= 75 LOC`), וחבר ל-`tools_registry.py` (`68 -> 69` כלי MCP).
  - Verification: `cmd /c python scripts/check_line_limits.py`
- [x] 1.5 צור `services/notification_service/services/notebooklm_v2_commands.py` (`<= 125 LOC`) וחווט `/nb list|add|audio|note` ב-`command_router.py` (`<= 200 LOC`).
  - Verification: `cmd /c uvx ruff check services/notification_service/`
- [x] 1.6 צור `tests/test_notebooklm_v2_actions.py` (`<= 185 LOC`), עדכן ספירת `TOOL_REGISTRY` (`68 -> 69`), והוסף תרחישי Eval דטרמיניסטיים ב-`evals/`.
  - Verification: `cmd /c uv run --with-requirements requirements.txt pytest tests/test_notebooklm_v2_actions.py -v`
- [x] 1.7 הרץ שער אימות מלא (`ruff`, `pytest`, `evals --strict`, `check_line_limits.py`, `openspec validate --all --strict`, `docker compose config -q`, `kubectl kustomize`), ארכב ל-`openspec/specs/` (`22` סה"כ) ועדכן `docs/STATE.md`.
  - Verification: `cmd /c openspec validate --all --strict`
- [x] 1.8 פרוס ב-Kubernetes (`ops-agent-service`, `mcp-server-service`, `notification-service`, `hitl-service` — `1/1 Running`, `0 restarts`), הרץ בדיקות עשן ופתח PR מענף `feat/phase29-notebooklm-v2` אל `main`.
  - Verification: `cmd /c kubectl get pods -n devworkspace-ops-crew`
