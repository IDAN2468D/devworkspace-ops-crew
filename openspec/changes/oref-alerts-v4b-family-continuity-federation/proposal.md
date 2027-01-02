# Proposal — Phase 48B (`oref-alerts-v4b-family-continuity-federation`)

## Why

לאחר השלמת **Phase 48A** (`#92`–`#94`, מדיניות התגוננות, מלאי ממ"ד ומודיעין מטחים), **Phase 48B** משלים את שכבת התגובה התפעולית והפדרציה ב-PR שני ממוקד: תזמור הסלמה משפחתית עם ערוצי גיבוי (`#95`), רציפות DevOps ותשתיות מול `k3s` / `SLO` / `local_pc_bridge` (`#96`), וחיבור מנוהל של 3 שרתי MCP חיצוניים מוכנים (`Miklat-MCP`, `pikud-a-oref-mcp`, `Red-Alert-Monitoring-Stack`) דרך ה-Zero-Trust `mcp_meta_broker` (`#87`).

## What Changes

- **MCP `#95` — `oref_family_comm_ops` (הסלמת צ'ק-אין משפחתי וערוצי גיבוי):** בדיקת סטטוס הסלמה (`escalation_status`, `fallback_plan`) למי שלא הגיב תוך `escalation_minutes`, והצעות `HITL v2` לשידור הודעת הרגעה אחידה (`propose_calm_broadcast`) ולהפעלת הסלמה (`propose_escalation`) עם מיסוך מלא של `PII`.
- **MCP `#96` — `oref_continuity_ops` (רציפות DevOps, תשתיות ומחשב מקומי):** בדיקת מצב רציפות ו-UPS/סוללה ב-`local_pc_bridge` (`continuity_status`, `pc_power_status`), והצעות `HITL v2` להקפאת Deployments ב-`k3s` (`propose_k8s_freeze`, `HIGH`), תיוג `external_emergency` בתקציב השגיאות של ה-SLO (`propose_slo_tag`, `MEDIUM`), וטיוטת מענה אוטומטי (`propose_autoresponder`, `MEDIUM`).
- **פדרציית שרתי MCP חיצוניים דרך `mcp_meta_broker` (`#87`):** קטלוג תבניות מאומתות (`shared/oref_federation_presets.py`) עבור `Miklat-MCP`, `pikud-a-oref-mcp` ו-`Red-Alert-Monitoring-Stack` עם אימות `HTTPS`/SSRF Guard, רישום דרך `HITL v2` (`CRITICAL`, `allow_auto_approve: false`) ומצב `read_only: true` כברירת מחדל.
- **הרחבת Agent `#52` ופקודות טלגרם:** חיבור `#95`, `#96` ותבניות הפדרציה ל-`OrefEmergencySuiteAgent` ולהוספת תתי-פקודות `/oref family | continuity | federate` עם כרטיסי HTML מוגני `XSS`.

## Capabilities

### New Capabilities
- `oref-alerts-v4b-family-continuity-federation`: מוסיף את כלי `MCP` `#95` ו-`#96`, קטלוג פדרציית 3 שרתי `MCP` חיצוניים דרך `#87`, הרחבת סוכן `#52`, פקודות טלגרם `/oref family | continuity | federate`, מדיניות `HITL v2` ו-Evals דטרמיניסטיים.

### Modified Capabilities
<!-- אין שינוי שובר בדרישות קיימות; מרחיב בצורה תואמת לאחור את סוכן #52 ופקודת /oref מ-Phase 48A. -->

## Non-Goals / Out of Scope

- **אין שינוי במונולית המורשה `app/`**: כל קוד חדש יתווסף אך ורק תחת `services/`, `shared/`, `evals/` ו-`tests/`.
- **תלות מוקדמת:** מיועד למימוש ומיזוג לאחר **Phase 48A** (`TOOL_REGISTRY: 94 -> 96`).
- **אין שליחת הודעות או הקפאת K8s אוטומטית ללא אישור:** כל פעולת כתיבה, הסלמה, הקפאת Deployments או רישום שרת MCP חיצוני עוברת דרך `HITL v2` (`allow_auto_approve: false`).
- **אין עקיפת חסימות `k8s-cluster-ops-mcp` או `mcp_broker_guard`:** חסימת `kube-system`/`secrets` (`403 K8S_RESOURCE_DENIED`) וחסימת SSRF/IP פרטי נשמרות במלואן.
- **אין חריגה מ-`200 LOC` ואין תלויות חדשות ב-`requirements.txt`.**

## Impact

- **ספירת כלים:** `TOOL_REGISTRY` עולה מ-**`94 -> 96`** (`#95`, `#96`); ספירת הסוכנים נשארת **`52`**.
- **שירותים מושפעים:** `shared/`, `services/mcp_server_service/`, `services/hitl_service/`, `services/ops_agent_service/`, `services/notification_service/`.
- **בדיקות ו-Evals:** `tests/test_phase48b_oref_mcp_suite.py`, עדכון assertions (`94 -> 96`), ו-`evals/oref_alerts_v4b.py`.
