# Tasks — `career-interview-coach-agent` (Phase 34B)

> **שער אישור קשיח (Human Gate):** אין להתחיל במימוש הקוד לפני אישור מפורש של המשתמש על `proposal.md`, `spec.md`, `design.md` ו-`tasks.md`.

## 1. סכמות, Kafka ו-RBAC
- [ ] **1.1** יצירת `shared/schemas_phase34_career.py` (`<= 130 LOC`).
- [ ] **1.2** הוספת `TOPIC_CAREER_DRILL_COMPLETED` ב-`shared/events_topics.py` ורישום `career_interview_coach` ב-`shared/rbac_matrix.py`.
  - **אימות:** `cmd /c uvx ruff check shared/`

## 2. מנוע קריירה, ראיונות ו-Pipeline וסוכן `#39` (`ops_agent_service`)
- [ ] **2.1** יצירת `services/ops_agent_service/career_coach.py` (`<= 185 LOC`) עם התאמת משרות (`0–100`), מחולל שאלות ראיון ומעקב משרות פר-`tenant_id`.
- [ ] **2.2** יצירת `services/ops_agent_service/agents_career.py` (`<= 120 LOC`, סוכן `#39`) וחיווט ב-`domain_router.py`.
  - **אימות:** `cmd /c uvx ruff check services/ops_agent_service/`

## 3. כלי MCP `#77` ומדיניות HITL
- [ ] **3.1** יצירת `services/mcp_server_service/tools_career.py` (`<= 145 LOC`), הרחבת `tools_registry_phase34.py` (`75 -> 77`) וחיבור ב-`tools_registry.py`.
- [ ] **3.2** הוספת מדיניות `career_outreach_draft` (`MEDIUM`, `allow_auto_approve: false`, `ttl_seconds: 900`) ל-`services/hitl_service/policies.yaml`.
  - **אימות:** `cmd /c uvx ruff check services/mcp_server_service/`

## 4. פקודת `/career` בטלגרם ו-Dockerfiles
- [ ] **4.1** יצירת `services/notification_service/services/career_commands.py` (`<= 165 LOC`) וחיווט `/career` ב-`command_router.py` (`<= 200 LOC`).
- [ ] **4.2** עדכון ה-`Dockerfile` של `notification_service`, `mcp_server_service` ו-`ops_agent_service`.
  - **אימות:** `cmd /c uvx ruff check services/notification_service/`

## 5. בדיקות, Evals ואימות שערים מלא
- [ ] **5.1** יצירת `tests/test_phase34_career_coach.py` (`<= 195 LOC`), עדכון ספירת כלי ה-MCP (`75 -> 77`) והוספת תרחישי Eval דטרמיניסטיים ב-`evals/datasets/`.
- [ ] **5.2** הרצת כל שערי האימות מה-`AGENTS.md`:
  - `cmd /c python scripts/check_line_limits.py`
  - `cmd /c uvx ruff check .`
  - `cmd /c uv run --with-requirements requirements.txt pytest tests/ -v`
  - `cmd /c uv run --with-requirements requirements.txt python -m evals.runner --mode deterministic --strict`
  - `cmd /c docker compose config -q`
  - `openspec validate --all --strict`
