# Tasks — `vehicle-ev-maintenance-ops` (Phase 35D)

> **שער אישור קשיח (Human Gate):** אין להתחיל במימוש הקוד לפני אישור מפורש של המשתמש על `proposal.md`, `spec.md`, `design.md` ו-`tasks.md`.

## 1. סכמות, Kafka, RBAC ו-HITL
- [ ] **1.1** יצירת `shared/schemas_phase35_vehicle.py` (`<= 130 LOC`), נושא `TOPIC_VEHICLE_RENEWAL_ALERT` ורישום RBAC.
- [ ] **1.2** הוספת מדיניות ו-handler `car_insurance_quote_draft` (`MEDIUM`, `allow_auto_approve: false`, `900s`) ב-`services/hitl_service/`.

## 2. מנוע תחזוקת רכב/EV וסוכן `#42`
- [ ] **2.1** יצירת `services/israel_lifeops_service/vehicle_ev_ops.py` (`<= 185 LOC`) וחשיפת נתיבי `/api/v1/il/vehicle/*`.
- [ ] **2.2** יצירת `services/ops_agent_service/agents_vehicle_ops.py` (`<= 120 LOC`) וחיווט ב-`domain_router.py`.

## 3. כלי MCP `#81` ופקודת `/car`
- [ ] **3.1** יצירת `services/mcp_server_service/tools_vehicle_ops.py` (`<= 145 LOC`), הרחבת `tools_registry_phase35.py` ואכיפת `tenant_id` ב-`server.py`.
- [ ] **3.2** יצירת `services/notification_service/services/car_commands.py` (`<= 160 LOC`), חיווט `/car` ב-`command_router.py` ועדכון `Dockerfiles`.

## 4. בדיקות, Evals ואימות שערים
- [ ] **4.1** יצירת `tests/test_phase35_vehicle_ops.py`, עדכון ספירת MCP והוספת תרחישי Eval דטרמיניסטיים.
- [ ] **4.2** הרצת כל 7 שערי האימות (`check_line_limits.py`, `ruff`, `pytest`, `evals`, `docker compose`, `openspec validate --all --strict`, `git diff app/`).
