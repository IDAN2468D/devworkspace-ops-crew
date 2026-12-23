# Design — `pc-focus-guard-and-pomodoro`

## 1. ארכיטקטורה וזרימת נתונים
```text
Telegram (`/focus start 50 | status | stop`) / MCP #61 (`pc_focus_session`)
  -> `services/notification_service/services/focus_commands.py` (RBAC + non-critical mute filter)
  -> `services/local_pc_bridge/focus_guard_router.py` (HMAC + Allowlist + duration 5..180m)
       ├─ `dry_run=True` -> returns `would_close` preview
       └─ `dry_run=False` (admin/HITL) -> closes allowlisted distraction apps only
  -> Publish `TOPIC_PC_FOCUS_SESSION` (`pc.focus.session`) -> `audit_service`
```

## 2. מיפוי קבצים ותקרת 200 שורות
| קובץ | פעולה | אחריות יחידה | תקרת שורות |
|---|---|---|---|
| `shared/schemas_pc_focus.py` | `Create` | מודלי Pydantic v2 לסשן פוקוס, סטטוס וסיכום | `<= 80` |
| `shared/events_topics.py` | `Modify` | הוספת `TOPIC_PC_FOCUS_SESSION = "pc.focus.session"` | `<= 160` |
| `shared/rbac_matrix.py` | `Modify` | רישום `pc_focus_session` | `<= 195` |
| `services/local_pc_bridge/focus_guard_router.py` | `Create` | נתיבי `/pc/focus/{start,status,stop}` עם Allowlist ו-HMAC | `<= 140` |
| `services/local_pc_bridge/main.py` | `Modify` | `bridge_app.include_router(focus_guard_router)` | `<= 200` |
| `services/notification_service/services/focus_commands.py` | `Create` | פקודת `/focus` + סינון השתקת התראות לא-קריטיות | `<= 135` |
| `services/mcp_server_service/tools_pc_focus.py` | `Create` | כלי MCP #61 `pc_focus_session` | `<= 95` |
| `services/mcp_server_service/tools_registry_phase26.py` | `Modify` | רישום `pc_focus_session` | `<= 110` |
| `tests/test_pc_focus_guard.py` | `Create` | בדיקות Allowlist, משך סשן, עקיפת CRITICAL ו-MCP #61 | `<= 180` |

## 3. אבטחה (Zero-Trust)
- **Strict Distraction Allowlist:** חסימה מוחלטת של תהליכי מערכת או כל תהליך שאינו ברשימת ה-Allowlist המוגדרת.
- **Safe Default (`dry_run=True`):** סגירת תהליכים בפועל מתבצעת רק עם `dry_run=False` והרשאת `admin`.
- **No Blind Suppression:** התראות `CRITICAL` לעולם לא מושתקות בזמן פוקוס.
