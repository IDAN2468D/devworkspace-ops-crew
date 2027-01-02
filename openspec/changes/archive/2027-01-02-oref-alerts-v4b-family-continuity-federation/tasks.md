# Tasks — Phase 48B (`oref-alerts-v4b-family-continuity-federation`)

> **תלות מוקדמת:** יש למזג ולארכב את **Phase 48A** (`oref-alerts-v4a-policy-readiness-intel`, `94` כלים) לפני פתיחת ענף המימוש של Phase 48B.

## 1. סכמות, RBAC ותבניות פדרציה

- [ ] 1.1 ליצור את `shared/schemas_phase48b_oref.py`, `shared/rbac_phase48b_oref.py` (וחיווט ל-`shared/rbac_matrix.py`), ו-`shared/oref_federation_presets.py` — אימות: `cmd /c uvx ruff check shared/schemas_phase48b_oref.py shared/rbac_phase48b_oref.py shared/oref_federation_presets.py`

## 2. כלי MCP `#95` ו-`#96` ורישום ב-`TOOL_REGISTRY`

- [ ] 2.1 ליצור את `services/mcp_server_service/tools_oref_family.py` (`#95` `oref_family_comm_ops`) ואת `services/mcp_server_service/tools_oref_continuity.py` (`#96` `oref_continuity_ops`) — אימות: `cmd /c uvx ruff check services/mcp_server_service/tools_oref_family.py services/mcp_server_service/tools_oref_continuity.py`
- [ ] 2.2 ליצור את `services/mcp_server_service/tools_registry_phase48b.py` ולחבר ל-`tools_registry.py` (`94 -> 96`) ול-`server.py` (`PHASE48B_STRICT_TENANT_TOOLS`) — אימות: `cmd /c uv run --with-requirements requirements.txt python scripts/check_line_limits.py`

## 3. `HITL v2`, הרחבת סוכן `#52`, טלגרם ו-Dockerfiles

- [ ] 3.1 ליצור את `services/hitl_service/handlers_phase48b_oref.py`, לחבר ל-`handlers.py` ולהוסיף 5 מדיניות ל-`services/hitl_service/policies.yaml` (`allow_auto_approve: false`) — אימות: `cmd /c uvx ruff check services/hitl_service/handlers_phase48b_oref.py services/hitl_service/handlers.py`
- [ ] 3.2 להרחיב את `services/ops_agent_service/agents_oref_suite.py` (עד `200 LOC`) וליצור את `services/notification_service/services/oref_v4b_commands.py` (`/oref family | continuity | federate`) ולחבר ב-`oref_commands.py` + עדכון שכבות `COPY` ב-Dockerfiles — אימות: `cmd /c docker compose config -q`

## 4. בדיקות, Evals ושער סגירה

- [ ] 4.1 לכתוב `tests/test_phase48b_oref_mcp_suite.py`, לעדכן assertions (`94 -> 96`), וליצור `evals/oref_alerts_v4b.py` — אימות: `cmd /c uv run --with-requirements requirements.txt --with pytest --with pytest-asyncio pytest tests/test_phase48b_oref_mcp_suite.py -v`
- [ ] 4.2 להריץ שערי אימות מלאים (`ruff`, `pytest`, `evals --strict`, `check_line_limits.py`, `docker compose config -q`, `git diff --name-only app/` ריק) — אימות: `cmd /c uvx ruff check .` && `cmd /c uv run --with-requirements requirements.txt --with pytest --with pytest-asyncio pytest tests/ -q` && `cmd /c uv run --with-requirements requirements.txt python -m evals.runner --mode deterministic --strict` && `cmd /c uv run --with-requirements requirements.txt python scripts/check_line_limits.py`

## Workflow follow-up

- לפתוח ענף `feat/phase48b-oref-family-continuity-federation` מ-`origin/main` לאחר מיזוג 48A, להגיש PR שני לביקורת `CodeRabbit` / `Context7`, ולאחר המיזוג לארכב ולעדכן את `docs/STATE.md`.
