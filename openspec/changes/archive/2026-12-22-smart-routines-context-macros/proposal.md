# Proposal — `smart-routines-context-macros`

## למה (Why)
כיום `devworkspace-ops-crew` תומך בפעולות נפרדות על המחשב המקומי (`/pc open`, `/pc status`), על האנדרואיד (`/phone open`), במזג האוויר (`/weather`) ובשירותי ישראל (`/il`), אך כל מעבר הקשר יומיומי (כמו תחילת עבודה, כניסה ל-Deep Focus או יציאה לנסיעה) דורש מהמשתמש לשלוח 3–5 פקודות נפרדות אחת אחרי השנייה.
מטרת השינוי היא להוסיף מנוע **Smart Routines & Context Macros** (`/macro`) שמאפשר:
1. להריץ שרשרת פעולות רב-מכשירית (`Windows PC` + `Android` + `Weather/IL Context`) בפקודה אחת קצרה בטלגרם (`/macro run <name>`).
2. לצפות בתצוגה מקדימה בטוחה (`dry_run`) לפני הרצה (`/macro preview <name>`), וגם לחשוף כלי `MCP` לקריאה בלבד (`preview_context_macro`) כך שסוכני המערכת ו-`voice_agent` יוכלו להציע ולאמת שגרות.
3. לשמור על אבטחת Zero-Trust מלאה: אכיפת `admin` RBAC, שימוש חוזר ב-Allowlists הקיימים (`PC_ALLOWED_APPS`, `PHONE_ALLOWED_APPS`), שימור אישורי `HITL MEDIUM` לפתיחת אפליקציות ב-PC, ופרסום אירוע ביקורת `macro.executed` ל-Kafka.

## מה משתנה (What Changes)
- **סכמות משותפות ונושא Kafka (`shared/`):**
  - יצירת `shared/schemas_macro.py` (`<= 80 LOC`) עם `MacroStepSpec`, `MacroDefinition`, `MacroStepOutcome`, `MacroRunReport`.
  - הוספת `TOPIC_MACRO_EXECUTED = "macro.executed"` ל-`shared/events_topics.py`.
  - רישום כלי ה-MCP החדש (`preview_context_macro`) ב-`shared/rbac_matrix.py`.
- **קטלוג ומנוע ריצת Macros (`services/notification_service/services/`):**
  - יצירת `macro_catalog.py` (`<= 160 LOC`) עם 5 שגרות ברירת מחדל (`work`, `focus`, `drive`, `dev_review`, `chill`) ותמיכה בהרחבה מאומתת דרך `MACRO_CATALOG_JSON`.
  - יצירת `macro_runner.py` (`<= 185 LOC`) המבצע אימות Allowlist, תצוגה מקדימה (`dry_run`), הרצת שלבי Read-Only, הפניית שלבי `pc_open` ל-HITL (`handle_pc_open`), הפעלת `phone_open` (`handle_phone_open`), ופרסום `macro.executed`.
  - יצירת `macro_commands.py` (`<= 165 LOC`) המממש `/macro list`, `/macro preview <name>` ו-`/macro run <name>` וחיווטו ב-`command_router.py` (תוך שמירה על `<= 200 LOC`).
- **כלי MCP Read-Only #51 (`services/mcp_server_service/`):**
  - יצירת `tools_macros.py` (`<= 130 LOC`) עם `preview_context_macro` (רשימת Macros או Dry-Run מובנה לשגרה ספציפית, `viewer`/`developer`/`admin`).
  - רישום ב-`tools_registry_phase24.py` (`50 -> 51` כלי MCP Gateway).

## יכולות (Capabilities)
### New Capabilities
- `smart-routines-context-macros`: הפעלה ותצוגה מקדימה של שגרות חכמות רב-מכשירית (`/macro list | preview <name> | run <name>`) מעל `local_pc_bridge`, `phone_bridge` ו-`weather`/`il`, כולל כלי MCP Read-Only (`preview_context_macro`) ואירוע Kafka `macro.executed`.

## גבולות גזרה (Non-Goals / Out of Scope)
- **אין לגעת ב-`app/`** (המונולית המורשת קפואה לחלוטין).
- אין הרצת פקודות Shell/PowerShell חופשיות מתוך Macro (`shell=True` אסור; רק סוגי שלבים סגורים ומאושרים: `pc_open`, `pc_status`, `phone_open`, `weather`, `il_transit`).
- אין עקיפה של `HITL` עבור פעולות `pc_open` — כל שלב `pc_open` ב-Macro עובר דרך `handle_pc_open` הקיים (תור `HITL MEDIUM`).
- אין הוספת שירות Docker/K8s חדש או תלויות Python חדשות (שימוש ב-`notification_service`, `mcp_server_service` ו-stdlib/Pydantic הקיימים בלבד).
- אין הוספת טבלאות DB או מיגרציות Alembic בשינוי זה (קטלוג דטרמיניסטי בזיכרון + override אופציונלי מ-`MACRO_CATALOG_JSON`).

## השפעה (Impact)
- **שירותים מושפעים:** `shared/`, `services/notification_service/`, `services/mcp_server_service/`.
- **הגדרות:** הוספת `MACRO_ENABLED` ו-`MACRO_CATALOG_JSON` ל-`services/notification_service/config.py` ול-`.env.example`.
- **בדיקות:** הוספת `tests/test_smart_routines_macros.py` (`<= 195 LOC`) ועדכון ספירת כלי ה-MCP (`50 -> 51`) בבדיקות הקיימות.
