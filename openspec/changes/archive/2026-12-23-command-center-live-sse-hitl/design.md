# Design — `command-center-live-sse-hitl`

## 1. ארכיטקטורה וזרימת נתונים
```text
Browser (`web/control-plane/command_center_live.js`)
  ├─ EventSource -> GET  /api/v1/command-center/stream (SSE, metadata only)
  ├─ Approve/Reject -> POST /api/v1/command-center/hitl/{id}/decision -> hitl_service
  └─ Quick Macro -> POST /api/v1/command-center/macros/{name}/run -> notification/macro engine
```

## 2. מיפוי קבצים ותקרת 200 שורות
| קובץ | פעולה | אחריות יחידה | תקרת שורות |
|---|---|---|---|
| `services/api_gateway/command_center_sse.py` | `Create` | SSE stream + HITL decision + Macro trigger endpoints | `<= 150` |
| `services/api_gateway/main.py` | `Modify` | רישום `command_center_sse.router` | `<= 200` |
| `web/control-plane/command_center_live.js` | `Create` | `EventSource`, רינדור HITL Queue וכפתורי Macro | `<= 190` |
| `web/control-plane/index.html` | `Modify` | הוספת סקציות Live Feed, HITL Queue ו-Macros | `<= 160` |
| `web/control-plane/styles.css` | `Modify` | עיצוב כרטיסי HITL, באדג' SSE חי וכפתורי Macro | `<= 200` |
| `services/mcp_server_service/tools_command_center.py` | `Create` | כלי MCP #56 `command_center_snapshot` | `<= 95` |
| `services/mcp_server_service/tools_registry_phase25.py` | `Modify` | רישום `command_center_snapshot` | `<= 110` |
| `shared/rbac_matrix.py` | `Modify` | רישום `command_center_snapshot` | `<= 190` |
| `tests/test_command_center_live_sse_hitl.py` | `Create` | בדיקות SSE, RBAC, HITL decision ו-Macro trigger | `<= 180` |

## 3. אבטחה (Zero-Trust)
- **Role Enforcement:** כל פעולת כתיבה (`hitl/decision`, `macros/run`) מחייבת `admin` role דרך `services/api_gateway/security.py`.
- **Safe SSE Payloads:** אין שידור טוקנים, כותרות Authorization או תוכן Clipboard גולמי בזרם ה-SSE.
- **Bounded Stream:** תמיכה ב-`max_events` לבדיקות דטרמיניסטיות ו-heartbeat למניעת חיבורים תקועים.
