# Proposal — `command-center-live-sse-hitl`

## Why
ב-PR #77 נוסף `control-plane-live-command-center` (`web/control-plane/command_center.js` + `services/api_gateway/command_center_router.py`) שמציג סטטוס חי של השירותים וה-PC Bridge.
כיום הדשבורד עובד ב-polling בסיסי, ואישורי HITL או הפעלת Macros (`/macro`) מתבצעים רק דרך טלגרם.
מטרת השינוי היא לשדרג את הדשבורד ל-**Command Center v2**:
1. ערוץ **SSE (Server-Sent Events)** חי ב-`api_gateway` שמזרים אירועי מערכת, סטטוס Bridge והתראות בזמן אמת לדפדפן.
2. **תור HITL אינטראקטיבי בדפדפן** — צפייה בבקשות ממתינות ולחיצת Approve / Reject ישירות מה-Control Plane (מסונכרן עם `hitl_service`).
3. **פאנל פעולות מהיר** — הפעלת Smart Routine Macros (`/macro`) וצפייה במטא-דאטה של ה-Clipboard Relay האחרון (ללא חשיפת סודות).

## What Changes
- **Backend SSE & HITL Actions (`services/api_gateway/`):**
  - יצירת `services/api_gateway/command_center_sse.py` (`<= 150 LOC`) עם `GET /api/v1/command-center/stream` (SSE heartbeat + live events), `POST /api/v1/command-center/hitl/{action_id}/decision`, ו-`POST /api/v1/command-center/macros/{macro_name}/run`.
  - חיווט ה-router ב-`services/api_gateway/main.py` (שמירה על `<= 200 LOC`).
- **Frontend Command Center v2 (`web/control-plane/`):**
  - יצירת `web/control-plane/command_center_live.js` (`<= 190 LOC`) לניהול `EventSource` עם auto-reconnect, רינדור תור HITL וכפתורי Macro מהירים (תוך שמירה על `command_center.js` מתחת ל-`200 LOC`).
  - עדכון ממוקד ב-`web/control-plane/index.html` ו-`styles.css` להוספת אזורי Live Feed, HITL Queue ו-Quick Macros.
- **כלי MCP #56 (`services/mcp_server_service/`):**
  - יצירת `tools_command_center.py` (`<= 95 LOC`) לחשיפת `command_center_snapshot` (קריאת סטטוס מרוכז + כמות HITL ממתינים) ורישום ב-`tools_registry_phase25.py`.

## Capabilities
### New Capabilities
- `command-center-live-sse-hitl`: סטרימינג SSE חי ב-Control Plane, אישור/דחיית HITL מהדפדפן, פאנל הפעלת Macros מהיר, וכלי MCP #56 (`command_center_snapshot`).

## Non-Goals / Out of Scope
- **אין לגעת ב-`app/`** (המונולית המורשת קפואה לחלוטין).
- אין מעבר לפריימוורק SPA כבד (React/Vite) — נשארים עם Vanilla JS מודולרי וקל משקל ב-`web/control-plane/`.
- אין הצגת ערכי Clipboard גולמיים או סודות בתוך זרם ה-SSE (מטא-דאטה בלבד).

## Impact
- **שירותים מושפעים:** `services/api_gateway/`, `web/control-plane/`, `services/mcp_server_service/`, `shared/rbac_matrix.py`.
- **בדיקות:** הוספת `tests/test_command_center_live_sse_hitl.py` (`<= 180 LOC`).
