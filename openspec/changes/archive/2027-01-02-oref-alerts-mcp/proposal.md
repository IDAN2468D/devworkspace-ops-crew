# Proposal: Phase 44 — Pikud HaOref Alerts MCP & Kubernetes Poller (`oref-alerts-mcp`)

## Why
המערכת רצה על אשכול `k3s` מקומי בישראל (`devworkspace-ops-crew`) וכוללת כבר כלי `MCP` לשירותים ישראליים ולתפעול `Kubernetes`, אך חסר כלי `MCP` ושירות ייעודי שדוגמים בזמן אמת את התראות פיקוד העורף (`alerts.json`), מסננים כפילויות ושולחים התראות למשתמש דרך ערוצי המערכת. הוספת `oref-alerts-mcp` מאפשרת להריץ דוגם יחיד ומבודד על `Docker` ו-`Kubernetes` (עם יציאת רשת מכתובת `IP` ישראלית), ולחשוף את הנתונים בצורה מאובטחת לסוכנים ולמשתמש.

## What Changes
- הוספת מיקרוסרוויס קל-משקל `services/oref_alerts_service/` (פורט `8017`, `replicas: 1` למניעת כפל דגימה) עם `Dockerfile` ייעודי, לולאת דגימה אסינכרונית מבוקרת (`>= 1s`), סינון כפילויות לפי `id`, וניתוב התראות ל-`notification-service` (אופציונלי, נשלט ע״י `OREF_NOTIFY_ENABLED`).
- הוספת כלי `MCP` חדש **`#90` (`oref_alerts_ops`)** תחת `services/mcp_server_service/` (`tools_oref_alerts.py`, `tools_registry_phase44.py`) עם פעולות קריאה (`active`, `history`, `status`, `list_subscriptions`) והצעות שינוי מבוקרות דרך `HITL v2` (`propose_subscribe`, `propose_unsubscribe`).
- הגדרות תשתית `Docker` ו-`Kubernetes`:
  - הוספת `oref-alerts-service` ל-`docker-compose.yml`.
  - יצירת `infra/k8s/base/services/oref-alerts-service.yaml` (`Deployment`, `Service`, `readinessProbe`/`livenessProbe`, הגבלות משאבים).
  - עדכון `infra/k8s/base/kustomization.yaml`, `infra/k8s/base/configmap.yaml`, `infra/k8s/overlays/local/kustomization.yaml` (תגית `:local` ו-`IfNotPresent`), ו-`infra/k8s/overlays/prod/network-policy.yaml` (Least-Privilege egress ל-DNS:53, `443`, `notification-service:8007` ו-`kafka:9092` בלבד).
- סכמות משותפות ב-`shared/schemas_phase44_oref.py`, בדיקות יחידה עם `Mock` דטרמיניסטי (`tests/test_oref_alerts.py`), ועדכון `evals/`.

## Capabilities

### New Capabilities
- `oref-alerts-mcp`: דגימה בזמן אמת של התראות פיקוד העורף (`alerts.json` ו-`AlertsHistory.json`) מכתובת `IP` ישראלית בתוך `Docker`/`Kubernetes`, סינון כפילויות, חשיפה ככלי `MCP` מאובטח (`oref_alerts_ops`), וניהול מנויי יישובים מבוקר `HITL v2`.

### Modified Capabilities
<!-- אין שינוי בדרישות של capabilities קיימות -->

## Non-Goals / Out of Scope
- **0 שינויים במונוליט המורשת `app/`** (`git diff --name-only app/` חייב להישאר ריק).
- **לא מחליף את מערכת ההתרעה הרשמית של פיקוד העורף**: ה-`API` אינו רשמי ואינו מיועד לשמש כמערכת הצלת חיים יחידה; כל תשובת כלי והתראה תכלול הערת בטיחות (`safety_disclaimer`).
- אין הפעלת `proxies` או `VPN` עוקפי חסימת מיקום בתוך הקוד; האחריות להרצה מתוך `IP` ישראלי (כגון אשכול `k3s` מקומי או אזור ענן ישראל `me-west1`) היא ברמת התשתית.
- אין שינוי בחוזי `API` קיימים, אין נגיעה בקובצי `tests/` קיימים, ואין שמירת סודות או טוקנים ב-Git.
- כל מודול `Python` חדש חייב לעמוד בתקרת `<= 200` שורות קוד (`scripts/check_line_limits.py`).

## Impact
- **שירותים חדשים**: `services/oref_alerts_service/` (`:8017`).
- **שירותים מושפעים**: `services/mcp_server_service/` (רישום `#90` ב-`tools_registry.py` ו-`config.py`), `shared/schemas_phase44_oref.py`.
- **תשתית**: `docker-compose.yml`, `infra/k8s/base/services/oref-alerts-service.yaml`, `infra/k8s/base/kustomization.yaml`, `infra/k8s/base/configmap.yaml`, `infra/k8s/overlays/local/kustomization.yaml`, `infra/k8s/overlays/prod/network-policy.yaml`.
- **אבטחה ו-Governance**: חסימת SSRF (רשימת URL קשיחה של `www.oref.org.il` בלבד), עיטוף `<untrusted_data source="oref_alerts">`, מיסוך מידע רגיש בפלט, ו-RBAC + `HITL v2` לעדכון רשימת יישובים מנויים.
