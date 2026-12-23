# Design — `control-plane-live-command-center`

## 1. ארכיטקטורה וזרימת נתונים
```text
Browser (`web/control-plane/`, RTL Hebrew)
  -> `command_center.js` (DOM textContent only, zero raw innerHTML)
  -> `api_gateway` (`command_center_router.py`):
       ├─ GET  /api/v1/control-plane/status
       │    ├─ hitl_service: GET /api/v1/hitl/pending (Graceful offline fallback)
       │    ├─ local_pc_bridge: GET /pc/stats (optional, <= 5s timeout)
       │    └─ macro_catalog: list built-in/custom macros (Read-Only)
       ├─ POST /api/v1/control-plane/briefing   -> `build_proactive_briefing` (Read-Only)
       └─ POST /api/v1/control-plane/hitl/{id}/decide -> RBAC (`developer`/`admin`) -> `hitl_service`
```

## 2. מיפוי קבצים ותקרת 200 שורות
| קובץ | פעולה | אחריות יחידה | תקרת שורות |
|---|---|---|---|
| `services/api_gateway/command_center_router.py` | `Create` | 3 נתיבי Command Center עם RBAC ו-Graceful Degradation | `<= 175` |
| `services/api_gateway/main.py` | `Modify` | רישום `command_center_router` | `<= 200` |
| `web/control-plane/command_center.js` | `Create` | משיכת סטטוס חי, תיבת HITL, כפתורי Briefing ו-Macros (ללא `innerHTML`) | `<= 195` |
| `web/control-plane/index.html` | `Modify` | הוספת סקציית Live Command Center וטעינת `command_center.js` | `<= 200` |
| `web/control-plane/styles.css` | `Modify` | סגנונות לכרטיסי Live HITL, סטטוס Bridge ו-Quick Actions | — |
| `tests/test_control_plane_command_center.py` | `Create` | בדיקות status, briefing, HITL decide RBAC ו-offline fallback | `<= 185` |

## 3. אבטחה (Zero-Trust)
- **XSS Prevention:** כל ערך שמוצג בדפדפן נכתב דרך `textContent` / `createElement` בלבד (ללא הזרקת HTML גולמית).
- **RBAC Enforcement:** משתמש עם תפקיד `viewer` נחסם (`403`) בקריאה ל-`POST /api/v1/control-plane/hitl/{id}/decide`.
- **No Secrets in Frontend:** כתובת ה-API היא נתיב יחסי (`/api/v1/control-plane/...`) ואין שימוש ב-`PC_BRIDGE_SECRET` בצד לקוח.
