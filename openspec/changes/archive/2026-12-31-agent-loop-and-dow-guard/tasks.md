# Tasks — `agent-loop-and-dow-guard` (Phase 30B)

> **שער אישור קשיח (Human Gate):** אין להתחיל במימוש הקוד לפני אישור מפורש של המשתמש על `proposal.md`, `spec.md`, `design.md` ו-`tasks.md`.

## 1. סכמות משותפות, Kafka ו-RBAC
- [ ] **1.1** יצירת `shared/schemas_phase30_loop_guard.py` (`<= 100 LOC`) עם `LoopGuardStepInput`, `LoopGuardDecision`, `SessionQuarantineState`, `BurnReportSummary`.
- [ ] **1.2** הוספת `TOPIC_AGENT_LOOP_QUARANTINED` ו-`TOPIC_AGENT_DOW_ALERT` ב-`shared/events_topics.py` ורישום `agent_loop_dow_guard` ב-`shared/rbac_matrix.py`.
  - **אימות:** `cmd /c uvx ruff check shared/`

## 2. מנוע `AgentLoopGuard` ב-`ops_agent_service`
- [ ] **2.1** יצירת `services/ops_agent_service/loop_guard.py` (`<= 195 LOC`) עם זיהוי כפילויות `SHA-256`, Ping-Pong, תקרת `max_turns`, תקרת `max_run_usd` (אינטראקטיבי vs Cron), זיהוי Cache-Busting ומדדי Prometheus.
- [ ] **2.2** הוספת הגדרות `LOOP_GUARD_*` ב-`services/ops_agent_service/config.py`, `.env.example` ו-`infra/k8s/base/configmap.yaml`.
  - **אימות:** `cmd /c uvx ruff check services/ops_agent_service/`

## 3. כלי MCP `#71`, HITL והתראת טלגרם
- [ ] **3.1** יצירת `services/mcp_server_service/tools_loop_guard.py` (`<= 145 LOC`) ועדכון `tools_registry_phase30.py` (`70 -> 71` כלי MCP).
- [ ] **3.2** הוספת מדיניות `agent_quarantine_release` (`HIGH`, `allow_auto_approve: false`, `ttl_seconds: 900`) ל-`services/hitl_service/policies.yaml`.
- [ ] **3.3** הוספת תמיכה בהתראת `agent.loop.quarantined` ב-`services/notification_service/`.
  - **אימות:** `cmd /c uvx ruff check services/mcp_server_service/ services/notification_service/`

## 4. בדיקות, Evals ואימות מלא
- [ ] **4.1** יצירת `tests/test_phase30_loop_dow_guard.py` (`<= 195 LOC`) והוספת תרחישי Eval דטרמיניסטיים ב-`evals/datasets/`.
- [ ] **4.2** הרצת כל שערי האימות מה-`AGENTS.md`:
  - `cmd /c python scripts/check_line_limits.py`
  - `cmd /c uvx ruff check .`
  - `cmd /c uv run --with-requirements requirements.txt pytest tests/ -v`
  - `cmd /c uv run --with-requirements requirements.txt python -m evals.runner --mode deterministic --strict`
  - `cmd /c docker compose config -q`
  - `openspec validate --all --strict`
