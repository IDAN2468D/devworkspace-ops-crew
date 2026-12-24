# Tasks — `calcom-smart-scheduling-bridge`

- [x] 3.1 הוסף מודלי Cal.com ל-`shared/schemas_phase28.py`, הוסף `TOPIC_MCP_CALCOM_BOOKING_REQUESTED` ל-`shared/events_topics.py`, ורשום `calcom_scheduling_bridge` ב-`shared/rbac_matrix.py`.
  - Verification: `cmd /c uvx ruff check shared/`
- [x] 3.2 הוסף מחבר Cal.com (`slots` Read-Only + `book` HITL-gated) ב-`services/ops_agent_service/mcp_connectors_phase28.py` (`<= 180 LOC`) והוסף מדיניות `calcom_book_meeting` ב-`services/hitl_service/policies.yaml`.
  - Verification: `cmd /c uvx ruff check services/ops_agent_service/ services/hitl_service/`
- [x] 3.3 צור `services/mcp_server_service/tools_calcom.py` (`<= 115 LOC`), חבר את `tools_registry_phase28.py` ל-`tools_registry.py` (65 -> 68 כלים), וחווט `/cal` ב-`phase28_commands.py`.
  - Verification: `cmd /c python scripts/check_line_limits.py`
- [x] 3.4 צור `tests/test_phase28_external_mcp_trio.py` (`<= 195 LOC`), עדכן ספירת `TOOL_REGISTRY` ל-`68`, והוסף תרחישי Eval דטרמיניסטיים ב-`evals/`.
  - Verification: `cmd /c uv run --with-requirements requirements.txt pytest tests/ -v`
- [x] 3.5 הרץ שער אימות מלא (`ruff`, `pytest`, `evals --strict`, `check_line_limits.py`, `openspec validate --all --strict`, `docker compose config -q`, `kubectl kustomize`), פרוס ב-K8s (`1/1 Running`, `0 restarts`), ארכב את 3 השינויים ל-`openspec/specs/`, עדכן `docs/STATE.md` ופתח PR מ-`feat/phase28-external-mcp-trio` אל `main`.
  - Verification: `cmd /c openspec validate --all --strict`
