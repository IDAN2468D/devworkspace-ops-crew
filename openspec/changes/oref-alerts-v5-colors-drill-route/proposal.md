# Proposal — Phase 49 (`oref-alerts-v5-colors-drill-route`)

## Why

לאחר השלמת **Phase 48A/48B** (`#92`–`#96`: מדיניות התגוננות, מלאי ממ"ד, מודיעין מטחים, הסלמה משפחתית, רציפות `k3s`/`SLO` ופדרציה), נותרו 3 פערים מרכזיים בהגנה בזמן אמת ובבדיקות שרידות:
1. יישור קו עם **העדכון החדש של אפליקציית פיקוד העורף** (דירוג צבעים וצלילים `Yellow / Red / Green` ברשימה כרונולוגית אחודה).
2. יכולת **תרגול יבש ו-Chaos Engineering** למדידת `Latency` ו-`SLA` מקצה לקצה בכל הערוצים (`PC Overlay`, `Telegram`, `Home Assistant`, `Voice PWA`) ללא הפעלת אזעקת אמת.
3. **מגן מסלול נהיגה חי** שמוצא מחסה **קדימה על ציר הנסיעה** ומסמן מקטעים ללא מחסה עם הנחיה קולית קצרה וחסרת הסחות.

## What Changes

- **מכונת מצבים `Yellow / Red / Green` (`shared/oref_state_machine.py`):** מימוש State Machine דטרמיניסטי (`idle` -> `yellow` -> `red` -> `green` -> `idle`) עם פרופיל צליל ייעודי לכל מצב, פיד כרונולוגי אחוד, הגנת `idempotency` ואיסור דריסה של מצב `red` פעיל על ידי `green`/`yellow` ישנים.
- **MCP `#97` — `oref_drill_chaos_ops` (תרגול יבש ו-Chaos Testing):** הרצת תרחישי Dry-Run דטרמיניסטיים (`standard_y_r_g`, `double_alert_dedupe`, `api_outage_fallback`, `stale_green_guard`), מדידת `Latency (ms)` לכל ערוץ והפקת דוח `SLA` עם דגל חובה `is_drill: true`. כל תרגיל Live מופנה ל-`HITL v2` (`HIGH`, `allow_auto_approve: false`).
- **MCP `#98` — `oref_route_shield_ops` (מגן מסלול נהיגה ומחסה קדימה):** סינון מקלטים וחניונים תת-קרקעיים שנמצאים **קדימה לאורך המסלול** (לפי כיוון תנועה/`heading`), זיהוי מקטעי `dead_zone` בכביש מהיר, והפקת הנחיה קולית קצרה (`<= 12` מילים) לנסיעה בטוחה ב-`Voice PWA` / רכב.
- **הרחבת Agent `#52` ופקודות טלגרם:** חיבור State Machine וכלים `#97`–`#98` ל-`OrefEmergencySuiteAgent` והוספת תתי-פקודות `/oref state | drill | route` עם כרטיסי HTML מוגני `XSS` ובאנר ברור ל-`is_drill: true`.

## Capabilities

### New Capabilities
- `oref-alerts-v5-colors-drill-route`: מוסיף מכונת מצבים `Yellow/Red/Green`, כלי `MCP` `#97` (`oref_drill_chaos_ops`), כלי `MCP` `#98` (`oref_route_shield_ops`), הרחבת סוכן `#52`, פקודות טלגרם `/oref state | drill | route`, בדיקות יחידה ו-Evals דטרמיניסטיים.

### Modified Capabilities
<!-- הרחבה תואמת לאחור בלבד של Agent #52 ופקודת /oref מ-Phase 48A/48B; אין שינוי שובר. -->

## Non-Goals / Out of Scope

- **אין שינוי במונולית המורשה `app/`**: כל קוד חדש יתווסף אך ורק תחת `shared/`, `services/`, `evals/` ו-`tests/`.
- **אין הפעלת התרעת אמת או שליחה למשפחה מתוך תרגיל:** כל פלט של `run_dry_drill` מסומן `is_drill: true` ומוגבל לסביבת sandbox/Dry-Run; כל הרצת Live עוברת דרך `HITL v2` (`allow_auto_approve: false`).
- **אין טענה לנתוני תנועה או מכ"ם חיים במקרה אופליין:** `oref_route_shield_ops` מחזיר `mode: "offline_cached"` ו-`safety_disclaimer` כשאין ספק ניווט חי.
- **תקרת `<= 200 LOC` לכל קובץ Python ואפס תלויות חדשות ב-`requirements.txt`.**

## Impact

- **ספירת כלים:** `TOOL_REGISTRY` עולה מ-**`96 -> 98`** (`#97`, `#98`); ספירת הסוכנים נשארת **`52`**.
- **שירותים מושפעים:** `shared/`, `services/mcp_server_service/`, `services/hitl_service/`, `services/ops_agent_service/`, `services/notification_service/`.
- **בדיקות ו-Evals:** `tests/test_phase49_oref_v5.py`, עדכון assertions (`96 -> 98`), ו-`evals/oref_alerts_v5.py`.
