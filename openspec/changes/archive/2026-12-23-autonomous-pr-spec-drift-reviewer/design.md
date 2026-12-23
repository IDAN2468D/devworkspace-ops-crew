# Design — `autonomous-pr-spec-drift-reviewer`

## 1. ארכיטקטורה וזרימת נתונים
```text
GitHub PR Watcher (`github_pr_watcher.py`) OR Telegram `/pr review <ref>` OR MCP `review_pr_spec_drift`
  -> `pr_drift_reviewer.py` (Read-Only, zero shell execution):
       1. Check frozen monolith (`app/**` -> `CRITICAL`, verdict=`blocked_policy`)
       2. Check 200-line module ceiling (`services/`, `shared/`, `evals/` -> `HIGH`, verdict=`needs_changes`)
       3. Invoke `check_openspec_drift(changed_files, change_name)` (Read-Only)
       4. Produce `PRDriftReviewReport` with Hebrew summary & HITL suggestion (`auto_merge=False`)
```

## 2. מיפוי קבצים ותקרת 200 שורות
| קובץ | פעולה | אחריות יחידה | תקרת שורות |
|---|---|---|---|
| `shared/schemas_pr_review.py` | `Create` | מודלי Pydantic v2 לדוח ביקורת PR | `<= 80` |
| `shared/rbac_matrix.py` | `Modify` | רישום `review_pr_spec_drift` כ-Read-Only | `<= 175` |
| `services/scheduler_service/pr_drift_reviewer.py` | `Create` | מנוע בדיקת `app/`, `<=200 LOC` ו-`OpenSpec` drift | `<= 165` |
| `services/scheduler_service/github_pr_watcher.py` | `Modify` | שילוב תוצאת הביקורת בסיכום ה-PR בטלגרם | `<= 195` |
| `services/mcp_server_service/tools_pr_reviewer.py` | `Create` | כלי MCP #54 `review_pr_spec_drift` (Read-Only) | `<= 95` |
| `services/mcp_server_service/tools_registry_phase24.py` | `Modify` | רישום `review_pr_spec_drift` | `<= 115` |
| `services/notification_service/services/pr_review_commands.py` | `Create` | פקודת `/pr review <ref>` + עיצוב עברי RTL | `<= 130` |
| `services/notification_service/services/command_router.py` | `Modify` | חיווט `/pr` (או דרך `phase16_commands.py`) לשמירה על `<= 200 LOC` | `<= 200` |
| `tests/test_pr_spec_drift_reviewer.py` | `Create` | בדיקות `app/` block, `>200 LOC` warning, clean PR ו-MCP | `<= 185` |

## 3. מדיניות Verdict
- **`blocked_policy`:** כל נגיעה בקובץ תחת `app/`.
- **`needs_changes`:** חריגת `>200 LOC` או OpenSpec Drift פעיל.
- **`approve`:** `0` ממצאי מדיניות חוסמים (`auto_merge` תמיד `False`).
