# PLAN — תוכנית ביצוע מדורגת: שלב 7 (Autonomous Engineering & Ops Platform)

- **ענף עבודה:** `feat/phase7-autonomous-ops-platform`
- **מדיניות פיתוח:** Spec-First (`PRD_PHASE7.md`, `SPEC_PHASE7.md`, `PLAN_PHASE7.md`), תקרת `<=200` שורות לכל מודול Python חדש, ללא נגיעה בתיקיית `app/` המורשת, ועם `In-Memory Fallback` מלא לטסטים.

## שלב 7.1: `IncidentSREAgent`, Operator Mode, `Learned Memory` ו-`Output Budgeting` (ימים 1–4)

- [ ] יצירת `shared/schemas_phase7.py` (<180 שורות) עם סכמות `IncidentDiagnosis`, `SecurityFindingVerdict`, `FinOpsAnomalyReport`, `LearnedInsight`, `A2ATaskState` ו-`BiTemporalEdge`.
- [ ] עדכון `shared/events.py` עם נושאי ה-Kafka החדשים (`sre.incident.diagnosed`, `security.cve.verified`, `finops.anomaly.detected`, `spec.drift.detected`, `a2a.task.updated`) ועדכון `ALL_TOPICS`.
- [ ] יצירת `services/ops_agent_service/output_budget.py` (<140 שורות) למימוש `Tool Output Budgeting` (תקרת 4,000 תווים + סינון חכם ללוגים/JSON).
- [ ] יצירת `services/ops_agent_service/learned_memory.py` (<170 שורות) למימוש `Agno Learned Memory` על `ChromaDB` עם שער אישור `save_learning` ב-`hitl-service`.
- [ ] יצירת `services/mcp_server_service/tools_sre.py` (<180 שורות) עם `query_prometheus_instant`, `query_tempo_traces` ו-`check_service_graph` (כולל Mock/In-Memory fallback לטסטים).
- [ ] יצירת `services/ops_agent_service/agents_sre.py` (<170 שורות) עם `IncidentSREAgent` וחיבורו ל-`OpsSupervisor` במצבי `route` ו-`tasks` ב-`agents.py`.
- [ ] הוספת Webhook ל-Alertmanager ב-`services/api_gateway/webhooks.py` ומשימת Operator Sweep (כל 15 דקות) ב-`services/scheduler_service/operator_jobs.py`.
- [ ] כתיבת בדיקות `tests/test_phase7_sre_and_memory.py` (כולל בדיקת Output Budgeting, אישור/דחיית Learned Memory וחקירת Alertmanager).

## שלב 7.2: צמד אבטחה (`AppSecTriageAgent` + `FalsifierAgent`) ו-`Durable Execution` (ימים 5–8)

- [ ] יצירת `services/mcp_server_service/tools_security.py` (<190 שורות) עם `scan_dependencies_osv`, `check_ingress_reachability` (ניתוח `infra/k8s/base/ingress.yaml` ו-`Dockerfile`ים) ו-`verify_spec_drift`.
- [ ] יצירת `services/ops_agent_service/agents_security.py` (<180 שורות) המממש את שרשרת `AppSecTriageAgent` → `FalsifierAgent` (עקרון "Evidence before severity" ו-"Never fake green").
- [ ] יצירת `services/ops_agent_service/durable_runner.py` (<180 שורות) המממש `DBOS Transact` על גבי ה-`PostgreSQL` הקיים (`@DBOS.workflow`, `@DBOS.step`) עם `InMemoryDurableRunner` לבדיקות.
- [ ] עדכון `services/hitl_service/policies.yaml` ו-`handlers.py` עבור פעולות `save_learning`, `sre_deployment_rollback`, `security_cve_patch_pr`, `finops_router_policy_update`, `docs_drift_pr` ו-`release_publish_tag`.
- [ ] כתיבת בדיקות `tests/test_phase7_security_and_durable.py` (כולל סימולציית נפילה/שחזור ללא שכפול צעד ו-Falsification של False Positive).

## שלב 7.3: `FinOpsTokenGuardian`, `SpecDriftAndDocsAgent`, `MeetingIntel` ו-`Knowledge Graph` (ימים 9–12)

- [ ] יצירת `services/ops_agent_service/knowledge_graph.py` (<180 שורות) לגרף ידע דו-זמני (`valid_from`/`valid_to`) המקשר שירותים, מאגרים, בעלים, SPEC ותקלות, וחשיפת `GET /api/v1/ops/graph/neighbors`.
- [ ] יצירת `services/ops_agent_service/agents_governance.py` (<195 שורות) הכולל `FinOpsTokenGuardianAgent`, `SpecDriftAndDocsAgent`, `ReleaseCaptainAgent` ו-`MeetingIntelAgent`.
- [ ] הרחבת `services/scheduler_service/operator_jobs.py` (<190 שורות) להוספת 4 המשימות הנותרות: `Pre-Meeting Context Dossier`, `Weekly DLQ & Postmortem Distillation` (כולל ייצוא ל-`evals/datasets/`), `Daily CVE Sweep` ו-`Post-Deploy Canary Verification`.
- [ ] עדכון `services/mcp_server_service/tools_registry.py` עם 6 כלי ה-MCP החדשים ואכיפת RBAC ב-`shared/rbac.py`.
- [ ] כתיבת בדיקות `tests/test_phase7_finops_drift_graph.py`.

## שלב 7.4: פרוטוקול `A2A v1.0.1`, Observability, Postman ואימות סופי (ימים 13–15)

- [ ] יצירת `services/api_gateway/a2a_router.py` (<190 שורות) החושף `GET /.well-known/agent-card.json` (חתום JWS), `POST /api/v1/a2a/tasks` (עם SSE) ו-`GET /api/v1/a2a/tasks/{task_id}` הממופה ל-`input-required` מול `hitl-service`.
- [ ] עדכון `infra/grafana/provisioning/dashboards/ops_crew_overview.json` ו-`infra/prometheus/alert_rules.yml` עם פאנלים והתראות לשלב 7 (SRE, AppSec, FinOps, Learned Memory, A2A, DBOS).
- [ ] עדכון `infra/k8s/base/configmap.yaml`, `.env.example` ו-`docker-compose.yml` עם משתני הסביבה החדשים (`DBOS_ENABLED`, `A2A_ENABLED`, `LEARNED_MEMORY_ENABLED`, `OUTPUT_BUDGET_CHARS`).
- [ ] הוספת תיקייה `12 - סוכנים אוטונומיים ו-A2A (Phase 7)` לאוסף ה-Postman (Agent Card, A2A Task, Alertmanager Webhook, Learned Memory, Knowledge Graph).
- [ ] הרחבת `evals/datasets/` ב-10 תרחישים חדשים עבור `IncidentSREAgent`, `FalsifierAgent`, `FinOps` ו-`SpecDrift` (סה"כ 40 תרחישים).
- [ ] כתיבת בדיקות `tests/test_phase7_a2a_and_release.py`.
- [ ] אימות תקרת `<=200` שורות לכל קובץ חדש, עדכון `PRD.md`, `SPEC.md`, `PLAN.md`, `STATE.md` ו-`README.md`, והרצת חבילת האימות המחייבת (`AGENTS.md`):

```bash
cmd /c uvx ruff check .
cmd /c uv run --with-requirements requirements.txt pytest tests/ -v
cmd /c uv run --with-requirements requirements.txt python -m evals.runner --mode deterministic --strict
cmd /c docker compose config -q
```
