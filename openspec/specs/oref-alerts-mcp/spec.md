# oref-alerts-mcp Specification

## Purpose

מספק דגימה אמינה ומאובטחת של התראות פיקוד העורף (`alerts.json` ו-`AlertsHistory.json`) מתוך שירות ייעודי ב-`Docker` ו-`Kubernetes`, וחשיפתן לסוכנים ככלי `MCP` מבוקר (`oref_alerts_ops`) עם סינון כפילויות ו-`HITL v2` לעדכון מנויי יישובים.

## Requirements

### Requirement: Single-source Pikud HaOref polling with BOM-safe parsing
המערכת SHALL לדגום את נקודות הקצה המורשות של פיקוד העורף בלבד (`alerts.json`, `AlertsHistory.json`) בקצב מינימלי של `1.0s`, לטפל ב-`UTF-8 BOM` ותגובות ריקות, ולסנן כפילויות לפי `id` של ההתראה.

#### Scenario: Active alert returned with BOM prefix
- **WHEN** `alerts.json` מחזיר JSON תקין עם תחילית `UTF-8 BOM` הכולל `id`, `title` ו-`data` (רשימת יישובים)
- **THEN** השירות מפענח את ההתראה בהצלחה, שומר אותה כאירוע פעיל, ומחזיר אותה ב-`/api/v1/oref/active` עם `safety_disclaimer`

#### Scenario: Empty or whitespace response means no active alert
- **WHEN** `alerts.json` מחזיר סטטוס `200` עם גוף ריק או תווי רווח בלבד
- **THEN** השירות מחזיר `active: false` ו-`alerts: []` ללא שגיאה

#### Scenario: Duplicate alert ID is deduplicated
- **WHEN** שתי דגימות רצופות מחזירות את אותו `alert.id`
- **THEN** ההתראה משוגרת לערוץ ההתראות פעם אחת בלבד (`deduplicated: true` בדגימה השנייה)

### Requirement: Offline fallback and geo-block resilience
המערכת SHALL לתמוך במצב `OREF_OFFLINE_FALLBACK=true` ל-`CI` ולריצה מחוץ לישראל, ולסמן כשלי רשת או חסימת `IP` (`403`/`timeout`) במצב `degraded` ללא הפלת הפוד ב-`Kubernetes`.

#### Scenario: Offline fallback enabled
- **WHEN** `OREF_LIVE_ENABLED=false` או `OREF_OFFLINE_FALLBACK=true` והפנייה החיצונית נכשלת
- **THEN** השירות מחזיר `mode: "offline_fallback"` ונתוני `Mock` דטרמיניסטיים עם `safety_disclaimer`, ו-`/health` ממשיך להחזיר `200 OK`

#### Scenario: Live mode geo-blocked with fallback disabled
- **WHEN** `OREF_LIVE_ENABLED=true`, `OREF_OFFLINE_FALLBACK=false` ו-`www.oref.org.il` מחזיר `403` או timeout
- **THEN** `/api/v1/oref/status` מסמן `poller_state: "degraded"` וקוד שגיאה `OREF_UPSTREAM_UNAVAILABLE` מבלי שהתהליך יקרוס

### Requirement: SSRF allowlist and untrusted data wrapping
המערכת SHALL לחסום כל `URL` חיצוני שאינו ברשימת ה-`allowlist` של `www.oref.org.il`, לעטוף כל שדה חיצוני בתגית `<untrusted_data source="oref_alerts">`, ולכלול `safety_disclaimer` בכל תשובת `MCP` או התראה.

#### Scenario: Non-allowlisted upstream URL rejected
- **WHEN** הוגדר `OREF_ALERTS_URL` שאינו תואם ל-`https://www.oref.org.il/WarningMessages/alert/...`
- **THEN** השירות מסרב לשלוח את הבקשה ומחזיר `403 OREF_SOURCE_DENIED`

#### Scenario: External text escaped against tag injection
- **WHEN** תוכן ההתראה החיצוני מכיל תגית סוגרת `</untrusted_data>`
- **THEN** השירות מנטרל את התגית לפני העטיפה ב-`<untrusted_data source="oref_alerts">`

### Requirement: MCP tool contract and HITL-gated subscriptions
המערכת SHALL לחשוף את כלי `MCP` `#90` (`oref_alerts_ops`) עם פעולות קריאה (`active`, `history`, `status`, `list_subscriptions`) והצעות שינוי מנויי יישובים (`propose_subscribe`, `propose_unsubscribe`) המנותבות דרך `HITL v2` עם `RBAC`.

#### Scenario: Viewer queries active alerts for city
- **WHEN** משתמש עם תפקיד `viewer` קורא ל-`oref_alerts_ops` עם `{"action": "active", "city": "ראשון לציון"}`
- **THEN** הכלי מחזיר התראות מסוננות ליישוב עם `read_only: true`, `executed_write: false`, `untrusted_data` ו-`safety_disclaimer`

#### Scenario: Operator proposes city subscription via HITL
- **WHEN** משתמש עם תפקיד `operator` קורא ל-`oref_alerts_ops` עם `{"action": "propose_subscribe", "city": "תל אביב - מרכז העיר"}`
- **THEN** הכלי אינו משנה את המנוי ישירות אלא מחזיר הצעת `HITL v2` (`executed_write: false`, `risk_level: "MEDIUM"`)

#### Scenario: Viewer denied subscription write proposal
- **WHEN** משתמש עם תפקיד `viewer` קורא ל-`oref_alerts_ops` עם `action: "propose_subscribe"` או `"propose_unsubscribe"`
- **THEN** `check_tool_role_permission` חוסם את הבקשה (`403 Forbidden`)

### Requirement: Docker and Kubernetes least-privilege deployment
המערכת SHALL לספק `Dockerfile`, רשומה ב-`docker-compose.yml` ומניפסטי `Kubernetes` (`Deployment` עם `replicas: 1`, `Service`, `ConfigMap`, `local` overlay ו-`NetworkPolicy`) עם הרשאות רשת מינימליות.

#### Scenario: Kustomize local and prod overlays render cleanly
- **WHEN** מריצים `kubectl kustomize infra/k8s/overlays/local` ו-`kubectl kustomize infra/k8s/overlays/prod`
- **THEN** שני ה-overlays מתרנדרים בהצלחה ללא שגיאות עם `oref-alerts-service` ב-`replicas: 1`, פרוב `/health` בפורט `8017`, ו-`NetworkPolicy` המגבילה egress ל-`53`, `443`, `8007` ו-`9092` בלבד

#### Scenario: Docker Compose config validates
- **WHEN** מריצים `docker compose config -q`
- **THEN** הפקודה יוצאת בקוד `0` וכוללת את השירות `oref-alerts-service` על פורט `8017`
