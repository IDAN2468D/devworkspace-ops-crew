# Tasks — `saas-billing-and-entitlements` (Phase 35C)

> **שער אישור קשיח (Human Gate):** אין להתחיל במימוש הקוד לפני אישור מפורש של המשתמש על `proposal.md`, `spec.md`, `design.md` ו-`tasks.md`.

## 1. סכמות, Kafka, RBAC ו-HITL
- [ ] **1.1** יצירת `shared/schemas_phase35_billing.py` (`<= 135 LOC`), נושאי Kafka ורישום RBAC.
- [ ] **1.2** הוספת מדיניות ו-handler `saas_plan_override` (`HIGH`, `allow_auto_approve: false`, `900s`) ב-`services/hitl_service/`.

## 2. מיקרוסרוויס `billing_service` (`:8014`)
- [ ] **2.1** יצירת `services/billing_service/{__init__,config,entitlements,webhooks,main}.py` (`<= 185 LOC` לכל קובץ) + `Dockerfile` + `requirements.txt`.
- [ ] **2.2** הוספת `billing-service` ל-`docker-compose.yml`, `.env.example` ו-`infra/k8s/base/services/billing-service.yaml`.

## 3. כלי MCP `#80` ופקודת `/billing`
- [ ] **3.1** יצירת `services/mcp_server_service/tools_billing.py` (`<= 150 LOC`), הרחבת `tools_registry_phase35.py` ואכיפת `tenant_id` ב-`server.py`.
- [ ] **3.2** יצירת `services/notification_service/services/billing_commands.py` (`<= 160 LOC`), חיווט `/billing` ב-`command_router.py` ועדכון `Dockerfiles`.

## 4. בדיקות, Evals ואימות שערים
- [ ] **4.1** יצירת `tests/test_phase35_billing_entitlements.py`, עדכון ספירת MCP והוספת תרחישי Eval דטרמיניסטיים.
- [ ] **4.2** הרצת כל 7 שערי האימות (`check_line_limits.py`, `ruff`, `pytest`, `evals`, `docker compose`, `openspec validate --all --strict`, `git diff app/`).
