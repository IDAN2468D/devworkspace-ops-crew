# Tasks: Phase 44 — `oref-alerts-mcp`

## 1. Schemas & Shared Constants

- [x] 1.1 יצירת `shared/schemas_phase44_oref.py` (`OrefAlert`, `OrefStatusResponse`, `OrefToolRequest`, `OREF_ALLOWED_URLS`, `SAFETY_DISCLAIMER`, `<= 200 LOC`) ואימות באמצעות `cmd /c uvx ruff check shared/schemas_phase44_oref.py`.

## 2. Oref Alerts Poller Microservice (`:8017`)

- [x] 2.1 יצירת `services/oref_alerts_service/{__init__.py,config.py,client.py,requirements.txt,Dockerfile}` עם כותרות דפדפן, פענוח `utf-8-sig` (BOM), תגובות ריקות, חסימת SSRF (`403 OREF_SOURCE_DENIED`) ו-`offline_fallback` דטרמיניסטי — ואימות בבדיקות `client` ב-`tests/test_oref_alerts.py` (`cmd /c uv run --with-requirements requirements.txt pytest tests/test_oref_alerts.py -k "client or bom or ssrf" -v`).
- [x] 2.2 יצירת `services/oref_alerts_service/{poller.py,main.py}` עם לולאת דגימה אסינכרונית (`>= 1.0s`), `dedup` לפי `id`, שמירת מנויים, ניתוב אופציונלי ל-`notification-service` (`POST /api/v1/notifications/test` עם `debounce_key="oref:<id>"`), ונקודות קצה `/health` ו-`/api/v1/oref/{active,history,status,subscriptions}` — ואימות באמצעות `cmd /c uv run --with-requirements requirements.txt pytest tests/test_oref_alerts.py -k "poller or dedup or degraded" -v`.

## 3. MCP Gateway Integration (`#90`)

- [x] 3.1 יצירת `services/mcp_server_service/{tools_oref_alerts.py,tools_registry_phase44.py}` ועדכון `services/mcp_server_service/{config.py,tools_registry.py}` לרישום `oref_alerts_ops` עם עיטוף `<untrusted_data source="oref_alerts">`, `safety_disclaimer`, `RBAC`, והצעות `HITL v2` (`propose_subscribe`, `propose_unsubscribe`) — ואימות באמצעות `cmd /c uv run --with-requirements requirements.txt pytest tests/test_oref_alerts.py -k "mcp or rbac or hitl" -v`.

## 4. Docker & Kubernetes Manifests (`k3s` / Local & Prod)

- [x] 4.1 עדכון `docker-compose.yml` להוספת שירות `oref-alerts-service` בפורט `8017:8017` עם `OREF_*` env vars ו-healthcheck — ואימות באמצעות `cmd /c docker compose config -q`.
- [x] 4.2 יצירת `infra/k8s/base/services/oref-alerts-service.yaml` (`replicas: 1`, `Recreate`, `runAsNonRoot: true`, probes `/health:8017`) ועדכון `infra/k8s/base/kustomization.yaml`, `infra/k8s/base/configmap.yaml`, `infra/k8s/overlays/local/kustomization.yaml`, ו-`infra/k8s/overlays/prod/network-policy.yaml` — ואימות באמצעות `kubectl kustomize infra/k8s/overlays/local` ו-`kubectl kustomize infra/k8s/overlays/prod`.

## 5. Verification Gates

- [x] 5.1 הרצת כל שערי האימות המקומיים: `cmd /c uvx ruff check .`, `cmd /c uv run --with-requirements requirements.txt pytest tests/ -v`, `cmd /c uv run --with-requirements requirements.txt python -m evals.runner --mode deterministic --strict`, `cmd /c python scripts/check_line_limits.py`, ואימות `git diff --name-only app/` ריק.
- [x] 5.2 בניית תמונות `Docker` מקומיות (`devworkspace-oref_alerts_service:local` ו-`devworkspace-mcp_server_service:local`) ופריסה ל-`k3s` המקומי (`kubectl apply -k infra/k8s/overlays/local`), ובדיקת `kubectl get pods -n devworkspace-ops-crew -l app=oref-alerts-service` + `/health`.

## Workflow follow-up

- פתיחת ענף `feat/oref-alerts-mcp` והרצת שער `Context7` + `CodeRabbit` + `PR` לפי `AGENTS.md`.
- לאחר השלמת האימות והמיזוג, העברת השינוי ל-archive (`openspec/specs/oref-alerts-mcp/spec.md`) ועדכון שורה ב-`docs/STATE.md`.
