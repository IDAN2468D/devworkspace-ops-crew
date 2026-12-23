# Proposal — `autonomous-pr-spec-drift-reviewer`

## Why
כיום `github_pr_watcher.py` מאתר Pull Requests פתוחים ומריץ סקירה כללית, אך אינו בודק אוטומטית את כללי הברזל של הפרויקט (`<=200 LOC`, אי-עריכה של `app/`, והתאמה ל-`OpenSpec` דרך `check_openspec_drift`).
מטרת השינוי היא להוסיף **Autonomous PR & Spec-Drift Auto-Reviewer**:
1. בדיקה דטרמיניסטית אוטומטית של כל PR (רשימת קבצים ששונו + ספירת שורות + `check_openspec_drift` + זיהוי שינויים אסורים ב-`app/`).
2. הפקת דוח ביקורת קצר ומובנה בעברית לטלגרם (`/pr review <owner/repo#num>`) עם המלצה מפורשת (`approve`, `needs_changes`, `blocked_policy`).
3. חשיפת כלי MCP Read-Only #54 (`review_pr_spec_drift`) כך שסוכני המערכת יוכלו להריץ ביקורת תאימות לפני מיזוג, **בלי** למזג או להגיב אוטומטית ב-GitHub ללא אישור אדם (`HITL`).

## What Changes
- **סכמות משותפות ו-RBAC (`shared/`):**
  - יצירת `shared/schemas_pr_review.py` (`<= 80 LOC`) עם `PRReviewVerdict`, `PRPolicyFinding`, `PRDriftReviewReport`.
  - רישום `review_pr_spec_drift` ב-`_PHASE24_READ_ONLY_MCP_TOOLS` ב-`shared/rbac_matrix.py`.
- **מנוע ביקורת דטרמיניסטי (`services/scheduler_service/`):**
  - יצירת `pr_drift_reviewer.py` (`<= 165 LOC`) המנתח רשימת קבצים ששונו + ספירת שורות, מפעיל `check_openspec_drift` (ללא shell), מזהה נגיעות ב-`app/` או חריגות `>200 LOC`, ומחזיר `PRDriftReviewReport`.
  - שילוב קריאה קצרה ב-`github_pr_watcher.py` (צירוף ממצאי מדיניות לסיכום ה-PR בטלגרם, עם `auto_merge: false`).
- **כלי MCP Read-Only #54 (`services/mcp_server_service/`):**
  - יצירת `tools_pr_reviewer.py` (`<= 95 LOC`) ורישום ב-`tools_registry_phase24.py`.
- **פקודת טלגרם `/pr review` (`services/notification_service/services/`):**
  - יצירת `pr_review_commands.py` (`<= 130 LOC`) וחיווט `/pr` ב-`command_router.py` (או ב-`phase16_commands.py` כדי לשמור על `command_router.py <= 200 LOC`).

## Capabilities
### New Capabilities
- `autonomous-pr-spec-drift-reviewer`: ביקורת אוטומטית Read-Only של Pull Requests מול כללי `AGENTS.md` (`<=200 LOC`, `app/` קפוא) ו-`OpenSpec` Drift, עם המלצת `HITL` ודוח בעברית בטלגרם + כלי MCP #54 (`review_pr_spec_drift`).

## Non-Goals / Out of Scope
- **אין לגעת ב-`app/`** (המונולית המורשת קפואה לחלוטין).
- אין מיזוג אוטומטי (`auto-merge`) ואין כתיבת תגובות אוטומטיות ל-GitHub API בלי אישור `HITL`.
- אין הרצת `git` / `shell` מתוך כלי ה-MCP.

## Impact
- **שירותים מושפעים:** `shared/`, `services/scheduler_service/`, `services/mcp_server_service/`, `services/notification_service/`.
- **בדיקות:** הוספת `tests/test_pr_spec_drift_reviewer.py` (`<= 185 LOC`).
