# Tasks — `smart-routines-context-macros`

## 1. סכמות משותפות, Kafka ו-RBAC (`shared/`)
- [x] 1.1 צור את `shared/schemas_macro.py` (`69 LOC <= 80`) עם `MacroStepKind`, `MacroStepSpec`, `MacroDefinition`, `MacroStepOutcome`, `MacroRunReport`.
- [x] 1.2 הוסף `TOPIC_MACRO_EXECUTED = "macro.executed"` ל-`shared/events_topics.py` (`119 LOC`) ו-`preview_context_macro` ל-`shared/rbac_matrix.py` (`165 LOC`).

## 2. קטלוג, מנוע ריצה ופקודת `/macro` (`services/notification_service/`)
- [x] 2.1 צור את `services/notification_service/services/macro_catalog.py` (`141 LOC <= 160`) עם 5 שגרות ברירת המחדל (`work`, `focus`, `drive`, `dev_review`, `chill`) ופרסר מאומת ל-`MACRO_CATALOG_JSON`.
- [x] 2.2 צור את `services/notification_service/services/macro_runner.py` (`<= 185 LOC`) המממש `preview_macro` (`dry_run`) ו-`run_macro` עם אכיפת Allowlists, הפניית `pc_open` ל-HITL, הפעלת `phone_open`, ושליחת `TOPIC_MACRO_EXECUTED`.
- [x] 2.3 צור את `services/notification_service/services/macro_commands.py` (`158 LOC <= 165`) המממש `/macro list`, `/macro preview <name>`, `/macro run <name>` עם `admin` RBAC.
- [x] 2.4 הוסף `macro_enabled` ו-`macro_catalog_json` ל-`services/notification_service/config.py` (`63 LOC`), וחווט `/macro` ב-`command_router.py` (`194 LOC <= 200`).

## 3. כלי MCP Read-Only #51 (`services/mcp_server_service/`)
- [x] 3.1 צור את `services/mcp_server_service/tools_macros.py` (`46 LOC <= 130`) עם `preview_context_macro` ורשום אותו ב-`tools_registry_phase24.py` (`48 LOC`, `50 -> 51`).

## 4. בדיקות ואימות מלא
- [x] 4.1 צור את `tests/test_smart_routines_macros.py` (`174 LOC <= 195`) ועדכן ספירת כלי ה-MCP (`50 -> 51`) ב-13 בדיקות קיימות.
- [x] 4.2 הרץ בטרמינל המקומי את שערי האימות וודא `0` שגיאות (`openspec validate` 3/3, `check_line_limits` OK, `ruff` 0 errors, `pytest` 630/630, `evals` 116/116).

## 5. סגירה וארכיון
- [ ] 5.1 ארכב את השינוי `smart-routines-context-macros` ב-`openspec` ועדכן שורת סיכום ב-`docs/STATE.md`.
