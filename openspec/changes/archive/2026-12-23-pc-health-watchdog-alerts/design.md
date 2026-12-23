# Design — `pc-health-watchdog-alerts`

## 1. ארכיטקטורה וזרימת נתונים
```text
scheduler_service (`pc_health_watchdog.py` — periodic job)
  -> `local_pc_bridge` (`health_watchdog_router.py`: GET /pc/health/metrics, HMAC)
       └─ Bounded psutil scan (CPU/RAM/Disk + top 5 pid/name/mem% ONLY, no cmdline)
  -> Threshold + State-Transition (`online <-> offline`) + 900s Cooldown Evaluator
  -> Publish `TOPIC_PC_HEALTH_ALERT` (`pc.health.alert`)
  -> notification_service (`/pchealth` + proactive Telegram alert with optional HITL action)
```

## 2. מיפוי קבצים ותקרת 200 שורות
| קובץ | פעולה | אחריות יחידה | תקרת שורות |
|---|---|---|---|
| `shared/schemas_pc_watchdog.py` | `Create` | מודלי Pydantic v2 למדדים, ספים והתראות | `<= 85` |
| `shared/events_topics.py` | `Modify` | הוספת `TOPIC_PC_HEALTH_ALERT = "pc.health.alert"` | `<= 155` |
| `shared/rbac_matrix.py` | `Modify` | רישום `pc_health_watchdog` | `<= 200` |
| `services/local_pc_bridge/health_watchdog_router.py` | `Create` | נתיב `GET /pc/health/metrics` מוגן HMAC עם סריקה מוגבלת | `<= 75` |
| `services/local_pc_bridge/main.py` | `Modify` | `bridge_app.include_router(health_watchdog_router)` | `<= 200` |
| `services/scheduler_service/pc_health_watchdog.py` | `Create` | הערכת ספים, מעקב `online/offline` ו-cooldown של 900s | `<= 155` |
| `services/mcp_server_service/tools_pc_watchdog.py` | `Create` | כלי MCP #59 `pc_health_watchdog` | `<= 100` |
| `services/mcp_server_service/tools_registry_phase25.py` | `Modify` | רישום `pc_health_watchdog` | `<= 110` |
| `tests/test_pc_health_watchdog.py` | `Create` | בדיקות ספים, cooldown, מעבר offline, חסימת cmdline ו-MCP | `<= 180` |

## 3. אבטחה (Zero-Trust)
- **No Sensitive Process Metadata:** לעולם לא קוראים או משדרים `cmdline` או `environ` של תהליכים.
- **No Unapproved Remediation:** ה-Watchdog רק מתריע; כל פעולה מתקנת (כגון עצירת תהליך) מחייבת אישור HITL מפורש.
- **Anti-Spam Cooldown:** מגבלת `900s` לכל סוג התראה מונעת הצפת טלגרם ו-Kafka.
