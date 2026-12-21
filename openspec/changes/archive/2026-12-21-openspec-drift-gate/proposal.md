# Proposal — `openspec-drift-gate`

## למה (Why)
הטמענו את **OpenSpec** כ-Workflow הרשמי ל-Spec-Driven Development ב-`devworkspace-ops-crew`, אבל כרגע אין מנגנון אוטומטי שבודק האם שינויי קוד (`git diff` או רשימת קבצים שהשתנו) תואמים לשינויים הפעילים ב-`openspec/changes/` או מפרים גבולות גזרה (`Non-Goals`, כגון הקפאת `app/`). חיבור ישיר בין `openspec/` ל-`MCP Gateway` ול-`SpecDriftAndDocsAgent` הופך את אכיפת ה-SDD לאוטומטית, אובייקטיבית ומדידה.

## מה משתנה (What Changes)
- הוספת כלי MCP Read-Only חדש: **`check_openspec_drift`** (מגדיל את `TOOL_REGISTRY` מ-`49` ל-`50` כלים) שמנתח רשימת קבצים שהשתנו (או `git diff` מקומי בטוח ללא Shell Injection) מול `openspec/changes/` ו-`openspec/specs/`.
- הוספת מתאם ייעודי ל-`SpecDriftAndDocsAgent` שמזין את ממצאי ה-OpenSpec Drift ישירות לדוח `SpecDriftReport` ולנושא Kafka הקיים `spec.drift.detected` (עם שער HITL `docs_drift_pr` בעת זיהוי סטייה).
- הוספת בדיקות יחידה ואינטגרציה ממוקדות (`tests/test_openspec_drift_gate.py`) ועדכון ספירת כלי ה-MCP בבדיקות הקיימות (`49 -> 50`).

## יכולות (Capabilities)
### New Capabilities
- `openspec-drift-gate`: בדיקת Read-Only של התאמת שינויי קוד למפרטי OpenSpec הפעילים, זיהוי הפרות `Non-Goals` (כגון נגיעה ב-`app/`), והפקת דוח סטייה מובנה ל-`SpecDriftAndDocsAgent`.

## גבולות גזרה (Non-Goals / Out of Scope)
- **אין לגעת ב-`app/`** (המונולית המורשת נשארת קפואה לחלוטין).
- אין לשנות קבצי שירותים אחרים מעבר ל-`services/mcp_server_service/`, `services/ops_agent_service/` (מתאם קל בלבד) ו-`tests/`.
- הכלי הוא **Read-Only בלבד** — אינו משנה קובצי קוד, אינו יוצר קומיטים, ואינו עורך אוטומטית קובצי `openspec/`.
- ללא התקנת תלויות Python חיצוניות חדשות (שימוש ב-stdlib + `pydantic` הקיים בלבד).

## השפעה (Impact)
- **שירותים מושפעים:** `services/mcp_server_service/`, `services/ops_agent_service/`.
- **בדיקות:** הוספת `tests/test_openspec_drift_gate.py` ועדכון בדיקות ספירת כלים (`49 -> 50`).
- **תאימות לאחור:** אפס שבירה של חוזי API קיימים או אוספי Postman.
