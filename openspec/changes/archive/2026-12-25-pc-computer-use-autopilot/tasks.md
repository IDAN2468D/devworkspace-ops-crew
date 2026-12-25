# Tasks — `pc-computer-use-autopilot` (Phase 36)

> **שער אישור קשיח (Human Gate):** אין להתחיל במימוש הקוד לפני אישור מפורש של המשתמש על `proposal.md`, `spec.md`, `design.md` ו-`tasks.md`.

## 1. סכמות, Kafka, RBAC ו-HITL CRITICAL
- [ ] **1.1** יצירת `shared/schemas_phase36_autopilot.py` (`<= 140 LOC`), הוספת נושאי `pc.autopilot.{planned,executed}` ורישום RBAC.
- [ ] **1.2** הוספת מדיניות `pc_autopilot_execute_plan` (`CRITICAL`, `allow_auto_approve: false`, `ttl_seconds: 600`) ב-`services/hitl_service/policies.yaml` ו-handler חתום `AuditLedgerSigner` ב-`handlers_phase36.py`.

## 2. מנוע ביצוע ו-Router ב-`local_pc_bridge` (Layer 3)
- [ ] **2.1** יצירת `services/local_pc_bridge/autopilot_executors.py` (`<= 185 LOC`) עם בדיקת Hard Deny לפני כל צעד, Allowlist קיצורי מקשים, `dry_run=True` כברירת מחדל ו-`PC_AUTOPILOT_LIVE_ENABLED=false`.
- [ ] **2.2** יצירת `services/local_pc_bridge/autopilot_router.py` (`<= 115 LOC`) וחיבורו ב-`services/local_pc_bridge/main.py` (`<= 200 LOC`).

## 3. מתכנן Vision→Steps וסוכן `#44` (`ops_agent_service`)
- [ ] **3.1** יצירת `services/ops_agent_service/pc_autopilot_planner.py` (`<= 180 LOC`) ו-`agents_pc_autopilot.py` (`<= 120 LOC`), וחיווט ב-`domain_router.py`.

## 4. כלי MCP `#83` ופקודת `/autopilot` בטלגרם
- [ ] **4.1** יצירת `services/mcp_server_service/tools_pc_autopilot.py` (`<= 150 LOC`) ו-`tools_registry_phase36.py` (`82 -> 83`), אכיפת `tenant_id` ב-`server.py`.
- [ ] **4.2** יצירת `services/notification_service/services/autopilot_commands.py` (`<= 165 LOC`), חיווט `/autopilot` ועדכון `Dockerfiles` (`.env.example` עם `PC_AUTOPILOT_LIVE_ENABLED=false`).

## 5. בדיקות, Evals ואימות 7 שערים
- [ ] **5.1** יצירת `tests/test_phase36_pc_autopilot.py` (`<= 195 LOC`), עדכון ספירת MCP (`82 -> 83`) והוספת תרחישי Eval דטרמיניסטיים ב-`evals/datasets/`.
- [ ] **5.2** הרצת כל 7 שערי האימות (`check_line_limits.py`, `ruff`, `pytest`, `evals --strict`, `docker compose config -q`, `openspec validate --all --strict`, `git diff app/`).
