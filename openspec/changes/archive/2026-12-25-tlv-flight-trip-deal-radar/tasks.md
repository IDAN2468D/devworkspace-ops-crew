# Tasks — `tlv-flight-trip-deal-radar` (Phase 35B)

> **שער אישור קשיח (Human Gate):** אין להתחיל במימוש הקוד לפני אישור מפורש של המשתמש על `proposal.md`, `spec.md`, `design.md` ו-`tasks.md`.

## 1. סכמות, Kafka ו-RBAC
- [ ] **1.1** יצירת `shared/schemas_phase35_travel.py` (`<= 125 LOC`) והוספת `TOPIC_TRAVEL_TLV_PRICE_DROP` + RBAC.

## 2. מנוע טיסות TLV וסוכן `#41`
- [ ] **2.1** יצירת `services/israel_lifeops_service/travel_tlv_radar.py` (`<= 185 LOC`) וחשיפת נתיבי `/api/v1/il/travel/*`.
- [ ] **2.2** יצירת `services/ops_agent_service/agents_travel_tlv.py` (`<= 120 LOC`) וחיווט ב-`domain_router.py`.

## 3. כלי MCP `#79` ופקודת `/trip`
- [ ] **3.1** יצירת `services/mcp_server_service/tools_travel_tlv.py` (`<= 145 LOC`), הרחבת `tools_registry_phase35.py` ואכיפת `tenant_id` ב-`server.py`.
- [ ] **3.2** יצירת `services/notification_service/services/trip_commands.py` (`<= 160 LOC`), חיווט `/trip` ב-`command_router.py` ועדכון `Dockerfiles`.

## 4. בדיקות, Evals ואימות שערים
- [ ] **4.1** יצירת `tests/test_phase35_travel_radar.py`, עדכון ספירת MCP והוספת תרחישי Eval דטרמיניסטיים.
- [ ] **4.2** הרצת כל 7 שערי האימות (`check_line_limits.py`, `ruff`, `pytest`, `evals`, `docker compose`, `openspec validate --all --strict`, `git diff app/`).
