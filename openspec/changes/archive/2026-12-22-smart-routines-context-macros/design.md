# Design — `smart-routines-context-macros`

## 1. ארכיטקטורה וזרימת נתונים

### זרימת טלגרם (`/macro list | preview <name> | run <name>`)
```text
Telegram `/macro run work`
  -> notification_service (`command_router.py` -> `macro_commands.py`)
  -> Admin RBAC (`resolve_pc_admin_role`) + `MACRO_ENABLED` guard
  -> `macro_catalog.py` (resolve macro definition + validate targets vs allowlists)
  -> `macro_runner.py`:
       ├─ step `pc_open`    -> `pc_actions.handle_pc_open` (HITL MEDIUM queue)
       ├─ step `pc_status`  -> `PCBridgeClient.get_stats()` (Read-Only)
       ├─ step `phone_open` -> `phone_commands._handle_phone_open` (MacroDroid HTTPS / Deep-Link Fallback)
       ├─ step `weather`    -> `weather_client` / `handle_weather_command` (Read-Only)
       └─ step `il_transit` -> `israel_lifeops_service` Read-Only query
  -> Publish `TOPIC_MACRO_EXECUTED` (`macro.executed`) to Kafka (silent offline fallback)
  -> Send consolidated Hebrew RTL summary to Telegram
```

### זרימת MCP Read-Only (`preview_context_macro`, כלי #51)
```text
OpsSupervisor / VoiceAgent / MCP Client
  -> `mcp_server_service` (`tools_macros.py::preview_context_macro`)
  -> RBAC: `viewer` / `developer` / `admin` (Read-Only)
  -> `macro_catalog.py` -> returns list of macros or dry-run `MacroRunReport` (no side effects)
```

## 2. מיפוי קבצים ותקרת 200 שורות

| קובץ | פעולה | אחריות יחידה | תקרת שורות |
|---|---|---|---|
| `shared/schemas_macro.py` | `Create` | מודלי Pydantic v2: `MacroStepKind`, `MacroStepSpec`, `MacroDefinition`, `MacroStepOutcome`, `MacroRunReport` | `<= 80` |
| `shared/events_topics.py` | `Modify` | הוספת `TOPIC_MACRO_EXECUTED = "macro.executed"` ל-`ALL_TOPICS` | `<= 125` |
| `shared/rbac_matrix.py` | `Modify` | הוספת `preview_context_macro` ל-`_PHASE24_READ_ONLY_MCP_TOOLS` | `<= 170` |
| `services/notification_service/services/macro_catalog.py` | `Create` | קטלוג 5 שגרות מובנות (`work`, `focus`, `drive`, `dev_review`, `chill`) + פרסר מאומת ל-`MACRO_CATALOG_JSON` | `<= 160` |
| `services/notification_service/services/macro_runner.py` | `Create` | מנוע `preview_macro` (`dry_run`) ו-`run_macro` עם אכיפת Allowlists, דיווח מובנה ופרסום `macro.executed` | `<= 185` |
| `services/notification_service/services/macro_commands.py` | `Create` | טיפול בפקודות `/macro list`, `/macro preview <name>`, `/macro run <name>` עם `admin` RBAC וסיכום בעברית | `<= 165` |
| `services/notification_service/services/command_router.py` | `Modify` | חיווט `/macro` ל-`macro_commands.handle_macro_command` וצמצום 2 שורות קיימות לשמירה על `<= 200 LOC` | `<= 200` |
| `services/notification_service/config.py` | `Modify` | הוספת `macro_enabled: bool = True` ו-`macro_catalog_json: str = ""` | `<= 120` |
| `services/mcp_server_service/tools_macros.py` | `Create` | כלי MCP #51 `preview_context_macro` (Read-Only) להצגת רשימת Macros או תצוגה מקדימה של Macro | `<= 130` |
| `services/mcp_server_service/tools_registry_phase24.py` | `Modify` | רישום `preview_context_macro` (`50 -> 51` כלי MCP) | `<= 65` |
| `.env.example` | `Modify` | הוספת `MACRO_ENABLED=true` ו-`MACRO_CATALOG_JSON=` | — |
| `tests/test_smart_routines_macros.py` | `Create` | בדיקות יחידה לכל תרחישי ה-Spec (כולל RBAC, Allowlist, HITL, Dry-Run, Kafka ו-MCP) | `<= 195` |

## 3. קטלוג שגרות ברירת מחדל (`DEFAULT_MACROS`)

| שם Macro | מטרה | שלבים |
|---|---|---|
| `work` | פתיחת סביבת פיתוח בוקר | `pc_open(vscode)` → `pc_open(terminal)` → `pc_open(chrome)` → `pc_status` → `weather(Rishon LeZion)` |
| `focus` | כניסה לסשן Deep Focus | `pc_open(vscode)` → `pc_open(spotify)` → `pc_status` |
| `drive` | הכנת רכב ונסיעה | `phone_open(waze)` → `phone_open(spotify)` → `weather(Rishon LeZion)` |
| `dev_review` | סביבת PR Review & API Testing | `pc_open(antigravity)` → `pc_open(postman)` → `pc_open(docker)` → `pc_status` |
| `chill` | מצב מנוחה ומוזיקה | `pc_open(spotify)` → `phone_open(youtube)` |

## 4. שיקולי אבטחה ובידוד
- **Zero Shell Execution:** סוגי השלבים המותרים מוגבלים ל-`Literal["pc_open", "pc_status", "phone_open", "weather", "il_transit"]` בלבד. כל סוג אחר נדחה ב-Pydantic validation.
- **Double Allowlist Check:** גם אם הוגדר `MACRO_CATALOG_JSON` מותאם אישית, כל שלב `pc_open` נבדק מול `DEFAULT_ALLOWED_APPS` / `PC_ALLOWED_APPS` וכל שלב `phone_open` נבדק מול `PHONE_ALLOWED_APPS`. שלב לא מורשה נחסם עם `status="blocked"` (`app_not_allowed`) בלי להפעיל גשר חיצוני.
- **RBAC:** `/macro list` ו-`/macro preview <name>` הם Read-Only (לכל צ'אט מורשה); `/macro run <name>` מחייב `Role.ADMIN` (`resolve_pc_admin_role`) ומחזיר `403` ל-`viewer`/`developer`.
- **HITL Preservation:** שלבי `pc_open` לעולם אינם מריצים תהליך ישירות — הם עוברים דרך `handle_pc_open` ונכנסים לתור `HITL MEDIUM` כנדרש במדיניות האבטחה.
