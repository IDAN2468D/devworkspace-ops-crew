# Design — `local-dev-env-doctor-and-autofix`

## 1. ארכיטקטורה וזרימת נתונים
```text
Telegram (`/doctor [all|ports|env|bridge]`) / MCP #63 (`dev_env_doctor`)
  -> `services/local_pc_bridge/dev_doctor_router.py` (GET /pc/doctor/report, HMAC)
       ├─ Port probe (allowlisted local DevWorkspace ports only)
       ├─ `.env.example` vs `.env` key-name diff ONLY (zero values read into output)
       └─ Remediation planner (`requires_hitl=True`, `auto_executed=False`)
  -> Publish `TOPIC_DEV_DOCTOR_REPORTED` (`dev.doctor.reported`, sanitized summary)
  -> `notification_service` (`doctor_commands.py` -> structured Hebrew/English report)
```

## 2. מיפוי קבצים ותקרת 200 שורות
| קובץ | פעולה | אחריות יחידה | תקרת שורות |
|---|---|---|---|
| `shared/schemas_dev_doctor.py` | `Create` | מודלי Pydantic v2 לבדיקות דוקטור, דוח והצעות תיקון | `<= 80` |
| `shared/events_topics.py` | `Modify` | הוספת `TOPIC_DEV_DOCTOR_REPORTED = "dev.doctor.reported"` | `<= 160` |
| `shared/rbac_matrix.py` | `Modify` | רישום `dev_env_doctor` | `<= 195` |
| `services/local_pc_bridge/dev_doctor_router.py` | `Create` | נתיב `GET /pc/doctor/report` לבדיקת פורטים ו-`.env` | `<= 145` |
| `services/local_pc_bridge/main.py` | `Modify` | `bridge_app.include_router(dev_doctor_router)` | `<= 200` |
| `services/notification_service/services/doctor_commands.py` | `Create` | פקודת `/doctor` בטלגרם | `<= 115` |
| `services/mcp_server_service/tools_dev_doctor.py` | `Create` | כלי MCP #63 `dev_env_doctor` | `<= 100` |
| `services/mcp_server_service/tools_registry_phase26.py` | `Modify` | רישום `dev_env_doctor` | `<= 110` |
| `tests/test_local_dev_env_doctor.py` | `Create` | בדיקות אפס-דליפת סודות, פורטים, HITL ו-MCP #63 | `<= 180` |

## 3. אבטחה (Zero-Trust)
- **Zero Secret Leakage:** קריאת `.env` מחלצת אך ורק `key = line.split("=", 1)[0].strip()` ובוליאני האם קיים ערך; שום ערך אינו מוחזר, נרשם ללוג או נשלח ל-Kafka.
- **No Arbitrary Port Scanning:** הסריקה מוגבלת ל-`127.0.0.1` ולרשימת הפורטים המורשית של DevWorkspace בלבד.
- **HITL-Only Remediation:** הדוקטור אינו מבצע שינויי מערכת בעצמו; כל תיקון מוצע מופנה ל-`hitl_service`.
