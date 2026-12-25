# Tasks — `meeting-to-action-autopilot` (Phase 35E)

> **שער אישור קשיח (Human Gate):** אין להתחיל במימוש הקוד לפני אישור מפורש של המשתמש על `proposal.md`, `spec.md`, `design.md` ו-`tasks.md`.

## 1. סכמות, Kafka, RBAC ו-HITL
- [ ] **1.1** יצירת `shared/schemas_phase35_meeting.py` (`<= 130 LOC`), נושא `TOPIC_MEETING_ACTIONS_EXTRACTED` ורישום RBAC.
- [ ] **1.2** הוספת מדיניות ו-handler `meeting_followup_bundle` (`MEDIUM`, `allow_auto_approve: false`, `900s`) ב-`services/hitl_service/`.

## 2. מנוע סיכום פגישות וסוכן `#43` (`ops_agent_service`)
- [ ] **2.1** יצירת `services/ops_agent_service/meeting_autopilot.py` (`<= 185 LOC`) ו-`agents_meeting_autopilot.py` (`<= 120 LOC`) וחיווט ב-`domain_router.py`.

## 3. כלי MCP `#82` ופקודת `/meet`
- [ ] **3.1** יצירת `services/mcp_server_service/tools_meeting_autopilot.py` (`<= 150 LOC`), השלמת `tools_registry_phase35.py` (`77 -> 82`) ואכיפת `tenant_id` ב-`server.py`.
- [ ] **3.2** יצירת `services/notification_service/services/meet_commands.py` (`<= 160 LOC`), חיווט `/meet` ב-`command_router.py` ועדכון `Dockerfiles`.

## 4. בדיקות, Evals ואימות שערים
- [ ] **4.1** יצירת `tests/test_phase35_meeting_autopilot.py`, עדכון ספירת MCP (`77 -> 82`) והוספת תרחישי Eval דטרמיניסטיים.
- [ ] **4.2** הרצת כל 7 שערי האימות (`check_line_limits.py`, `ruff`, `pytest`, `evals`, `docker compose`, `openspec validate --all --strict`, `git diff app/`).
