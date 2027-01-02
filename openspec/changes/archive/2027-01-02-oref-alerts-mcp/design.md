# Design: Phase 44 — Pikud HaOref Alerts MCP & Kubernetes Poller (`oref-alerts-mcp`)

## Context
ראה `proposal.md` למוטיבציה. הארכיטקטורה הקיימת כוללת את `mcp-server-service` (`:8008`, `89` כלי `MCP` עד `Phase 43`), `notification-service` (`:8007` עם `POST /api/v1/notifications/test` וערוצי `Telegram`/`Slack`/`Email`), `kafka` (`:9092`), ואשכול `k3s` מקומי בישראל תחת `infra/k8s/`. כרגע אין שירות דגימה ייעודי להתראות פיקוד העורף, ולא נכון לשים לולאת דגימה של `1s` בתוך שער ה-`MCP` עצמו.

## Goals / Non-Goals

**Goals:**
- לבודד את הדגימה הרציפה (`>= 1s`) של `alerts.json` ו-`AlertsHistory.json` בתוך מיקרוסרוויס יחיד ב-`Docker`/`Kubernetes` (`services/oref_alerts_service/`, פורט `8017`, `replicas: 1`).
- לחשוף את כלי `MCP` `#90` (`oref_alerts_ops`) עם `RBAC`, עיטוף `<untrusted_data source="oref_alerts">`, `safety_disclaimer`, ו-`HITL v2` עבור הוספה/הסרה של יישובים מנויים.
- להבטיח תאימות מלאה ל-`CI` ולפיתוח מחוץ לישראל דרך `OREF_OFFLINE_FALLBACK=true` עם `Mock` דטרמיניסטי.
- לשמור על תקרת `<= 200` שורות קוד לכל מודול `Python` חדש (`scripts/check_line_limits.py`).

**Non-Goals:**
- לא מוסיפים תלות בספריות צד-שלישי לא-רשמיות שאינן מתוחזקות (כמו `pikud-haoref-api` ב-`Node.js`); משתמשים ישירות ב-`httpx` הקיים בפרויקט מול `alerts.json` עם כותרות תואמות וטיפול ב-`BOM`.
- לא משנים חוזי API קיימים ב-`notification-service`, לא משנים קבצים ב-`app/`, ולא מריצים `VPN`/פרוקסי בתוך הקוד.
- לא מגדירים `HPA` מעל `1` רפליקה עבור הדוגם, כדי למנוע כפל דגימות וחסימת `rate-limit` מ-`www.oref.org.il`.

## Decisions

1. **מיקרוסרוויס ייעודי (`services/oref_alerts_service/`, `:8017`) במקום לולאה בתוך `mcp-server-service`:**
   - *נימוק*: הפרדת אחריות ב-`Kubernetes` — `mcp-server-service` נשאר stateless/request-driven, והדוגם רץ כ-`Deployment` יחיד (`replicas: 1`) עם `NetworkPolicy` ייעודית ו-`readinessProbe`/`livenessProbe`.
   - *חלופה שנשקלה*: הוספת משימת רקע ל-`israel-lifeops-service` (`:8013`). נפסל כדי לא לחשוף את הדוגם לחוקי השינוי והעומס של שירות החשבונות/דילים ולבודד כשלים.

2. **לקוח `httpx` ישיר מול `www.oref.org.il` עם `allowlist` קשיח:**
   - *נימוק*: `httpx` כבר מותקן בפרויקט, מאפשר `timeout` קשיח (`<= 5s`), `utf-8-sig` לטיפול ב-`BOM`, ובדיקות קלות עם `MockTransport`.
   - *חלופה שנשקלה*: `Zontex/python-red-alert` או `LeonMelamud/pikud-a-oref-mcp`. נפסל כדי למנוע תלות ב-`dependencies` חיצוניים נוספים ולשמור על שליטה מלאה ב-`SSRF guard`, `untrusted_data` ו-`offline_fallback`.

3. **שליחת התראות עם `dedup` דרך `notification-service` הקיים (`POST /api/v1/notifications/test`) ו-`Kafka` אופציונלי:**
   - *נימוק*: שימוש חוזר בתשתיות הטלגרם/וובהוק הקיימות עם `debounce_key="oref:<id>"`, ללא שמירת בוט-טוקן כפול בפוד של הדוגם.
   - *הערת בטיחות*: כל הודעה ותשובת `MCP` כוללת הערה שה-`API` לא-רשמי ואינו תחליף לאפליקציית פיקוד העורף הרשמית.

4. **הפעלה אמינה ב-`Kubernetes` המקומי (`k3s` בישראל) וב-`Prod`:**
   - `infra/k8s/base/services/oref-alerts-service.yaml`: `replicas: 1`, `Recreate` strategy (מניעת שני פודים דוגמים בזמן rollout), `cpu: 50m/250m`, `memory: 64Mi/256Mi`, פרוב `/health` בפורט `8017`, `runAsNonRoot: true`.
   - `infra/k8s/overlays/local/kustomization.yaml`: תמונת `devworkspace-oref_alerts_service:local` עם `imagePullPolicy: IfNotPresent`.
   - `infra/k8s/overlays/prod/network-policy.yaml`: מדיניות `oref-alerts-least-privilege` — Ingress מ-`mcp-server-service`, `ops-agent-service`, `api-gateway`, `scheduler-service` בלבד (פורט `8017`); Egress ל-DNS (`53`), HTTPS (`443`), `notification-service` (`8007`), ו-`kafka` (`9092`) בלבד.

## File Map & 200-Line Ceiling Compliance

| קובץ | פעולה | תפקיד | עמידה בתקרת `<= 200 LOC` |
| :--- | :--- | :--- | :--- |
| `shared/schemas_phase44_oref.py` | חדש | מודלי `Pydantic`, קודי שגיאה, קבועים ו-`safety_disclaimer` | `~90` שורות |
| `services/oref_alerts_service/__init__.py` | חדש | אתחול חבילה | `~1` שורה |
| `services/oref_alerts_service/config.py` | חדש | `OrefAlertsSettings` (`OREF_*`) | `~50` שורות |
| `services/oref_alerts_service/client.py` | חדש | `OrefClient` עם `SSRF allowlist`, כותרות, `utf-8-sig` ו-`Mock` | `~130` שורות |
| `services/oref_alerts_service/poller.py` | חדש | לולאת דגימה אסינכרונית, `dedup` לפי `id`, שמירת היסטוריה ומנויים ב-`/app/data/oref_alerts.db` (או זיכרון ב-`mock`), ושליחה ל-`notification-service` | `~150` שורות |
| `services/oref_alerts_service/main.py` | חדש | שרת `FastAPI` (`:8017`): `/health`, `/api/v1/oref/{active,history,status,subscriptions}` | `~110` שורות |
| `services/oref_alerts_service/requirements.txt` | חדש | תלויות מינימליות (`fastapi`, `uvicorn`, `pydantic`, `pydantic-settings`, `httpx`) | `~6` שורות |
| `services/oref_alerts_service/Dockerfile` | חדש | תמונת `python:3.12-slim` ב-`EXPOSE 8017` | `~18` שורות |
| `services/mcp_server_service/tools_oref_alerts.py` | חדש | לקוח HTTP/InMemory + פונקציית `oref_alerts_ops` + הצעות `HITL v2` | `~150` שורות |
| `services/mcp_server_service/tools_registry_phase44.py` | חדש | רישום MCP `#90` ו-`check_phase44_tool_role` | `~65` שורות |
| `services/mcp_server_service/tools_registry.py` | עריכה | חיבור `PHASE44_TOOL_SPECS` ו-`check_phase44_tool_role` | `< 200` שורות |
| `services/mcp_server_service/config.py` | עריכה | `oref_alerts_enabled`, `oref_alerts_service_url` | `~60` שורות |
| `docker-compose.yml` | עריכה | הוספת שירות `oref-alerts-service` (`8017:8017`) | YAML |
| `infra/k8s/base/services/oref-alerts-service.yaml` | חדש | `Deployment` (`replicas: 1`, `Recreate`), `Service` (`:8017`), `PVC` קטן או `emptyDir` | YAML |
| `infra/k8s/base/kustomization.yaml` | עריכה | הוספת `services/oref-alerts-service.yaml` | YAML |
| `infra/k8s/base/configmap.yaml` | עריכה | משתני `OREF_*` (ללא סודות) | YAML |
| `infra/k8s/overlays/local/kustomization.yaml` | עריכה | תגית `:local` ל-`devworkspace-oref_alerts_service` | YAML |
| `infra/k8s/overlays/prod/network-policy.yaml` | עריכה | הוספת `oref-alerts-least-privilege` | YAML |
| `tests/test_oref_alerts.py` | חדש | בדיקות `BOM`, `dedup`, `SSRF`, `RBAC`, `HITL v2` ו-`offline_fallback` | `~160` שורות |

## Risks / Trade-offs
- **[חסימת מיקום מחוץ לישראל]** → הרצה על `k3s` מקומי בישראל (או ענן `me-west1`), ותמיכה מובנית ב-`OREF_OFFLINE_FALLBACK=true` ב-`CI` כדי לא לשבור בדיקות ו-readiness.
- **[שינוי פורמט ב-API לא-רשמי של פיקוד העורף]** → פירוק זהיר עם `try/except`, שדה `poller_state: "degraded"` והחזרת שגיאת `OREF_UPSTREAM_UNAVAILABLE` ללא קריסת תהליך.
- **[הצפת התראות או כפל דגימה בזמן rollout]** → שימוש ב-`replicas: 1`, `strategy.type: Recreate`, דגימה מינימלית `>= 1.0s`, וסינון כפילויות לפי `id` + `debounce_key`.
- **[תלות יתר בשירות להתראות חירום]** → הצגת `safety_disclaimer` קבוע בכל תשובת `MCP` והתראה יוצאת.

## Migration Plan & Rollback
1. בניית תמונת `Docker` מקומית: `docker build -f services/oref_alerts_service/Dockerfile -t devworkspace-oref_alerts_service:local .` ובנייה מחדש של `mcp-server-service`.
2. טעינה ל-`k3s` המקומי ופריסה דרך `kubectl apply -k infra/k8s/overlays/local` (תחילה עם `OREF_LIVE_ENABLED=false` לאימות בריאות, ולאחר מכן הפעלת `OREF_LIVE_ENABLED=true`).
3. **Rollback**: כיבוי `OREF_LIVE_ENABLED=false` ו-`OREF_ALERTS_ENABLED=false` ב-`ConfigMap`, או `kubectl delete -f infra/k8s/base/services/oref-alerts-service.yaml` ללא השפעה על שאר 18 השירותים.
