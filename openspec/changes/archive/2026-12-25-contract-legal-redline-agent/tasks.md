# Tasks — `contract-legal-redline-agent` (Phase 34A)

> **שער אישור קשיח (Human Gate):** אין להתחיל במימוש הקוד לפני אישור מפורש של המשתמש על `proposal.md`, `spec.md`, `design.md` ו-`tasks.md`.

## 1. סכמות, Kafka ו-RBAC
- [ ] **1.1** יצירת `shared/schemas_phase34_contract.py` (`<= 125 LOC`).
- [ ] **1.2** הוספת `TOPIC_CONTRACT_AUDIT_COMPLETED` ב-`shared/events_topics.py` ורישום `contract_redline_audit` ב-`shared/rbac_matrix.py`.
  - **אימות:** `cmd /c uvx ruff check shared/`

## 2. מנוע ניתוח חוזים וסוכן `#38` (`ops_agent_service`)
- [ ] **2.1** יצירת `services/ops_agent_service/contract_analyzer.py` (`<= 185 LOC`) עם זיהוי סעיפי סיכון (HE/EN), ניקוד `0–100`, ניסוחים חלופיים, חילוץ תאריכי חידוש והבהרה משפטית.
- [ ] **2.2** יצירת `services/ops_agent_service/agents_contract.py` (`<= 120 LOC`, סוכן `#38`) וחיווט ב-`domain_router.py`.
  - **אימות:** `cmd /c uvx ruff check services/ops_agent_service/`

## 3. כלי MCP `#76` ומדיניות HITL
- [ ] **3.1** יצירת `services/mcp_server_service/tools_contract.py` (`<= 140 LOC`) ו-`tools_registry_phase34.py` (`<= 100 LOC`), וחיבור ב-`tools_registry.py`.
- [ ] **3.2** הוספת מדיניות `contract_counter_draft` (`HIGH`, `allow_auto_approve: false`, `ttl_seconds: 900`) ל-`services/hitl_service/policies.yaml`.
  - **אימות:** `cmd /c uvx ruff check services/mcp_server_service/`

## 4. פקודת `/contract` בטלגרם ו-Dockerfiles
- [ ] **4.1** יצירת `services/notification_service/services/contract_commands.py` (`<= 160 LOC`) וחיווט `/contract` ב-`command_router.py` (`<= 200 LOC`).
- [ ] **4.2** עדכון ה-`Dockerfile` של `notification_service`, `mcp_server_service` ו-`ops_agent_service`.
  - **אימות:** `cmd /c uvx ruff check services/notification_service/`

## 5. בדיקות, Evals ואימות שערים מלא
- [ ] **5.1** יצירת `tests/test_phase34_contract_redline.py` (`<= 195 LOC`), עדכון ספירת כלי ה-MCP והוספת תרחישי Eval דטרמיניסטיים ב-`evals/datasets/`.
- [ ] **5.2** הרצת כל שערי האימות מה-`AGENTS.md`:
  - `cmd /c python scripts/check_line_limits.py`
  - `cmd /c uvx ruff check .`
  - `cmd /c uv run --with-requirements requirements.txt pytest tests/ -v`
  - `cmd /c uv run --with-requirements requirements.txt python -m evals.runner --mode deterministic --strict`
  - `cmd /c docker compose config -q`
  - `openspec validate --all --strict`
