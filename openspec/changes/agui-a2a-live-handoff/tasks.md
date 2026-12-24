# Tasks — `agui-a2a-live-handoff` (Phase 30A)

> **שער אישור קשיח (Human Gate):** אין להתחיל במימוש הקוד לפני אישור מפורש של המשתמש על `proposal.md`, `spec.md`, `design.md` ו-`tasks.md`.

## 1. סכמות משותפות, Kafka ו-RBAC
- [ ] **1.1** יצירת `shared/schemas_phase30_handoff.py` (`<= 110 LOC`) עם `MCPProvenanceRecord`, `A2AHandoffEvent`, `AGUIResumeInterruptRequest`, `AGUIResumeInterruptResponse`.
- [ ] **1.2** הוספת `TOPIC_AGUI_A2A_HANDOFF` ו-`TOPIC_AGUI_A2A_RESUMED` ב-`shared/events_topics.py` ורישום `agui_a2a_handoff_bridge` ב-`shared/rbac_matrix.py`.
  - **אימות:** `cmd /c uvx ruff check shared/`

## 2. גשר `AG-UI ↔ A2A` ב-API Gateway
- [ ] **2.1** יצירת `services/api_gateway/ag_ui_a2a_bridge.py` (`<= 180 LOC`) עם `POST /api/v1/ag-ui/a2a/stream` ו-`POST /api/v1/ag-ui/a2a/tasks/{task_id}/resume`, כולל `sanitize_a2ui_surface`, אימות `tenant_id`/RBAC ו-HITL check.
- [ ] **2.2** חיווט הנתב ב-`services/api_gateway/main.py`.
  - **אימות:** `cmd /c uvx ruff check services/api_gateway/`

## 3. כלי MCP `#70` ומדיניות HITL
- [ ] **3.1** יצירת `services/mcp_server_service/tools_agui_a2a_bridge.py` (`<= 140 LOC`) ו-`services/mcp_server_service/tools_registry_phase30.py` (`<= 90 LOC`), וחיבור ב-`tools_registry.py`.
- [ ] **3.2** הוספת מדיניות `a2a_interrupt_resume` (`HIGH`, `allow_auto_approve: false`, `ttl_seconds: 900`) ל-`services/hitl_service/policies.yaml`.
  - **אימות:** `cmd /c uvx ruff check services/mcp_server_service/`

## 4. Control Plane UI
- [ ] **4.1** הוספת תצוגת Handoff Timeline, תגיות `mcp_provenance`, וכפתור עריכת פרמטרים/המשכת משימה ב-`web/control-plane/` (ללא `innerHTML` גולמי).

## 5. בדיקות, Evals ואימות מלא
- [ ] **5.1** יצירת `tests/test_phase30_agui_a2a_handoff.py` (`<= 195 LOC`) והוספת תרחישי Eval דטרמיניסטיים ב-`evals/datasets/`.
- [ ] **5.2** הרצת כל שערי האימות מה-`AGENTS.md`:
  - `cmd /c python scripts/check_line_limits.py`
  - `cmd /c uvx ruff check .`
  - `cmd /c uv run --with-requirements requirements.txt pytest tests/ -v`
  - `cmd /c uv run --with-requirements requirements.txt python -m evals.runner --mode deterministic --strict`
  - `cmd /c docker compose config -q`
  - `openspec validate --all --strict`
