# Proposal — `control-plane-live-command-center`

## Why
כיום `web/control-plane` (`:8091`) מציג משטחי הדגמה סטטיים של `AG-UI / A2UI` בלבד, וכל פעולת תפעול יומיומית (אישור/דחיית `HITL`, בדיקת סטטוס `local_pc_bridge`, הרצת תצוגה מקדימה של `/macro`, ושליפת `/briefing`) מחייבת שליחת פקודות בטלגרם.
מטרת השינוי היא לשדרג את `web/control-plane` ל-**Live Command Center** מאובטח בעברית RTL:
1. להציג תיבת **Live HITL Inbox** אמיתית עם כפתורי `Approve` / `Reject` (מאחורי אימות RBAC `admin` / `developer`).
2. להציג כרטיס **Bridge & Services Health** חי (כולל `local_pc_bridge` עם CPU/RAM/Disk ומצב `killed`).
3. להוסיף פאנל **Quick Actions** שמציג תוצאות Read-Only מ-`/briefing` ו-`/macro preview` ומאפשר הרצת `/macro` מאושרת בלחיצה.

## What Changes
- **Backend Aggregator (`services/api_gateway/`):**
  - יצירת `command_center_router.py` (`<= 175 LOC`) עם נתיבים:
    - `GET /api/v1/control-plane/status` — מצב חי של `hitl_service` (ממתינות), `local_pc_bridge` (`/health` + `/pc/stats` אופציונלי), ורשימת `macros` מ-`macro_catalog`.
    - `POST /api/v1/control-plane/briefing` — מריץ `build_proactive_briefing` במצב Read-Only (`morning` / `drive`).
    - `POST /api/v1/control-plane/hitl/{action_id}/decide` — מעביר `approve`/`reject` ל-`hitl_service` עם אימות תפקיד RBAC (`developer`/`admin`).
  - חיווט `include_router` ב-`services/api_gateway/main.py` (תוך שמירה על `<= 200 LOC`).
- **Frontend UI (`web/control-plane/`):**
  - עדכון `index.html`, `styles.css` ופיצול לוגיקת ה-Live Command Center לקובץ `command_center.js` (`<= 195 LOC`, שמירה על UI נקי, RTL עברי, סניטציית XSS ללא `innerHTML` גולמי).
  - שמירת תאימות מלאה למשטחי ה-`AG-UI / A2UI` הקיימים ב-`app.js`.

## Capabilities
### New Capabilities
- `control-plane-live-command-center`: מרכז בקרה חי ב-`web/control-plane` (`:8091`) המציג תור HITL אמיתי, בריאות `local_pc_bridge` ושירותים, תצוגת `/briefing` 2.0 ותצוגה מקדימה של `/macro` עם הגנת RBAC ו-XSS.

## Non-Goals / Out of Scope
- **אין לגעת ב-`app/`** (המונולית המורשת קפואה לחלוטין).
- אין שמירת סיסמאות או סודות ב-`web/control-plane` (הפרונטאנד פונה רק ל-`api_gateway`).
- אין ביצוע פעולות `pc_open` בלי לעבור דרך `HITL` הקיים.
- אין הוספת פריימוורק JS/build step חדש (Vanilla HTML/CSS/JS קיימים בלבד).

## Impact
- **שירותים מושפעים:** `services/api_gateway/`, `web/control-plane/`.
- **בדיקות:** הוספת `tests/test_control_plane_command_center.py` (`<= 185 LOC`).
