# Design — `openspec-drift-gate`

## 1. ארכיטקטורה וזרימת נתונים (Architecture & Data Flow)
```text
Client / Agent
  -> MCP Gateway (`check_openspec_drift`, Read-Only)
  -> `tools_openspec_drift.py` (path validation + OpenSpec folder inspection)
  -> JSON Drift Result (`has_drift`, `violations`, `missing_spec_updates`)
  -> `openspec_drift_bridge.py` -> `SpecDriftAndDocsAgent.inspect_drift(...)`
  -> `SpecDriftReport` (+ optional Kafka `spec.drift.detected` / HITL `docs_drift_pr`)
```

## 2. מבנה קבצים ותקרת 200 שורות (File Layout & LOC Ceiling)

| קובץ | פעולה | אחריות יחידה (Single Responsibility) | תקרת שורות |
|---|---|---|---|
| `services/mcp_server_service/tools_openspec_drift.py` | `Create` | לוגיקת ניתוח Read-Only של `changed_files` מול `openspec/changes/` + בדיקות אבטחה ו-`app/` freeze | `<= 160` |
| `services/mcp_server_service/tools_registry_phase24.py` | `Create` | רישום הגדרת הכלי `check_openspec_drift` (`PHASE24_TOOL_SPECS`, `49 -> 50`) כדי לא לחרוג מ-200 שורות ב-`tools_registry_ext.py` | `<= 60` |
| `services/mcp_server_service/tools_registry_phase23.py` | `Modify` | צירוף `PHASE24_TOOL_SPECS` לייצוא (שינוי של 2–3 שורות בלבד, נשאר `< 75 LOC`) | `<= 75` |
| `services/ops_agent_service/openspec_drift_bridge.py` | `Create` | גשר דק המחבר בין תוצאת `check_openspec_drift` ל-`SpecDriftAndDocsAgent.inspect_drift` / `inspect_and_publish` | `<= 120` |
| `tests/test_openspec_drift_gate.py` | `Create` | בדיקות יחידה ואינטגרציה לכל תרחישי ה-Spec (Happy path, `app/` violation, missing spec, path traversal, agent bridge) | `<= 190` |

## 3. חוזה כלי MCP (JSON Input / Output Schema)
- **שם הכלי:** `check_openspec_drift`
- **הרשאות (`required_roles`):** `("viewer", "developer", "admin")` (Read-Only)

### Input Schema
```json
{
  "changed_files": ["services/mcp_server_service/tools_openspec_drift.py"],
  "change_name": "openspec-drift-gate",
  "repo_root": "."
}
```
- `changed_files` (`array[string]`, חובה, 1–200 נתיבים יחסיים)
- `change_name` (`string`, אופציונלי — אם ריק, בודק אם קיים לפחות שינוי פעיל אחד תקין תחת `openspec/changes/`)
- `repo_root` (`string`, אופציונלי — מוגבל לתיקיית הפרויקט או תיקיית טסטים זמנית, ללא יציאה מחוץ לשורש)

### Output Schema
```json
{
  "status": "ok",
  "has_drift": false,
  "active_changes": ["openspec-drift-gate"],
  "drifted_files": [],
  "violations": [],
  "missing_spec_updates": [],
  "summary": "No OpenSpec drift detected."
}
```

## 4. שיקולי אבטחה וביצועים (Security & Constraints)
- **ללא הרצת Shell:** הבדיקה מבוססת לחלוטין על `pathlib.Path` ו-`re` (regex `^[a-z0-9][a-z0-9-]{0,63}$` עבור `change_name`), ללא `subprocess`.
- **מניעת Path Traversal:** דחיית כל נתיב עם `..` או נתיב מוחלט מחוץ ל-`repo_root`, והתעלמות/סימון הפרה אם מופיעים `.env` או `secrets/`.
- **תאימות מלאה:** `agents_governance.py` לא גדל מעבר ל-200 שורות כי הגשר נמצא במודול ייעודי `openspec_drift_bridge.py`.
