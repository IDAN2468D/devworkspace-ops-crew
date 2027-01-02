# Tasks — Phase 48A (`oref-alerts-v4a-policy-readiness-intel`)

## 1. סכמות, RBAC ונתוני Offline

- [ ] 1.1 ליצור את `shared/schemas_phase48a_oref.py`, `shared/rbac_phase48a_oref.py` (וחיווט ל-`shared/rbac_matrix.py`), ו-`shared/oref_policy_data.py` — אימות: `cmd /c uvx ruff check shared/schemas_phase48a_oref.py shared/rbac_phase48a_oref.py shared/oref_policy_data.py`

## 2. מנועי אחסון ומודיעין

- [ ] 2.1 ליצור את `services/mcp_server_service/oref_readiness_store.py` (SQLite מבודד-`tenant`, תפוגות `30/14/3`, דיווחי מקלטים) — אימות: `cmd /c uvx ruff check services/mcp_server_service/oref_readiness_store.py`
- [ ] 2.2 ליצור את `services/mcp_server_service/oref_intel_engine.py` (`barrage_clusters`, `recovery_stats`, `safe_windows`, `weekly_digest` מעל `storage_ro`) — אימות: `cmd /c uvx ruff check services/mcp_server_service/oref_intel_engine.py`

## 3. כלי MCP `#92`–`#94` ורישום ב-`TOOL_REGISTRY`

- [ ] 3.1 ליצור את `tools_oref_policy.py` (`#92`), `tools_oref_readiness.py` (`#93`) ו-`tools_oref_intel.py` (`#94`) — אימות: `cmd /c uvx ruff check services/mcp_server_service/tools_oref_policy.py services/mcp_server_service/tools_oref_readiness.py services/mcp_server_service/tools_oref_intel.py`
- [ ] 3.2 ליצור את `services/mcp_server_service/tools_registry_phase48a.py` ולחבר ל-`tools_registry.py` (`91 -> 94`) ול-`server.py` (`PHASE48A_STRICT_TENANT_TOOLS`) — אימות: `cmd /c uv run --with-requirements requirements.txt python scripts/check_line_limits.py`

## 4. `HITL v2`, סוכן `#52`, טלגרם ו-Dockerfiles

- [ ] 4.1 ליצור את `services/hitl_service/handlers_phase48a_oref.py`, לחבר ל-`handlers.py` ולהוסיף 3 מדיניות ל-`services/hitl_service/policies.yaml` (`allow_auto_approve: false`) — אימות: `cmd /c uvx ruff check services/hitl_service/handlers_phase48a_oref.py services/hitl_service/handlers.py`
- [ ] 4.2 ליצור את `services/ops_agent_service/agents_oref_suite.py` (Agent `#52`) ולחבר דומיין `oref_emergency_suite` ב-`domain_router_phase35.py` — אימות: `cmd /c uvx ruff check services/ops_agent_service/agents_oref_suite.py services/ops_agent_service/domain_router_phase35.py`
- [ ] 4.3 ליצור את `services/notification_service/services/oref_v4a_commands.py` (`/oref policy | kit | intel`) ולחבר ב-`oref_commands.py` + עדכון שכבות `COPY` ב-Dockerfiles — אימות: `cmd /c docker compose config -q`

## 5. בדיקות, Evals ושער סגירה

- [ ] 5.1 לכתוב `tests/test_phase48a_oref_mcp_suite.py`, לעדכן assertions (`91 -> 94`, `51 -> 52`), וליצור `evals/oref_alerts_v4a.py` — אימות: `cmd /c uv run --with-requirements requirements.txt --with pytest --with pytest-asyncio pytest tests/test_phase48a_oref_mcp_suite.py -v`
- [ ] 5.2 להריץ שערי אימות מלאים (`ruff`, `pytest`, `evals --strict`, `check_line_limits.py`, `docker compose config -q`, `git diff --name-only app/` ריק) — אימות: `cmd /c uvx ruff check .` && `cmd /c uv run --with-requirements requirements.txt --with pytest --with pytest-asyncio pytest tests/ -q` && `cmd /c uv run --with-requirements requirements.txt python -m evals.runner --mode deterministic --strict` && `cmd /c uv run --with-requirements requirements.txt python scripts/check_line_limits.py`

## Workflow follow-up

- לפתוח ענף `feat/phase48a-oref-policy-readiness-intel` מ-`origin/main`, להגיש PR ראשון, ולאחר המיזוג לארכב ולעבור ל-Phase 48B.
