# Design — `pr-drift-webhook-autofix`

## 1. ארכיטקטורה וזרימת נתונים
```text
GitHub Webhook (`pull_request`: opened | synchronize | reopened)
  -> api_gateway (`webhooks_github.py`: HMAC verify + SHA dedup)
  -> scheduler_service (`pr_drift_autofix.py` -> reuses `pr_drift_reviewer.py`)
       ├─ Formats idempotent PR comment (`<!-- openspec-drift-bot -->`)
       ├─ Generates suggested `spec.md` delta if drift found
       └─ Enqueues HITL action via `hitl_service` (for live comment/patch)
  -> notification_service (`pr_review_commands.py`: `/pr autofix <num>`)
  -> Publish `TOPIC_PR_DRIFT_WEBHOOK_EVALUATED` (`pr.drift.webhook.evaluated`)
```

## 2. מיפוי קבצים ותקרת 200 שורות
| קובץ | פעולה | אחריות יחידה | תקרת שורות |
|---|---|---|---|
| `shared/schemas_pr_autofix.py` | `Create` | מודלי Pydantic v2 ל-Webhook Trigger, Comment ו-Autofix | `<= 85` |
| `shared/events_topics.py` | `Modify` | הוספת `TOPIC_PR_DRIFT_WEBHOOK_EVALUATED` | `<= 140` |
| `shared/rbac_matrix.py` | `Modify` | רישום `pr_drift_autofix_suggest` | `<= 185` |
| `services/scheduler_service/pr_drift_autofix.py` | `Create` | יצירת comment אידמפוטנטי והצעת `spec.md` delta | `<= 165` |
| `services/api_gateway/webhooks_github.py` | `Modify` | חיווט `pull_request` webhook עם dedup ל-`pr_drift_autofix` | `<= 200` |
| `services/notification_service/services/pr_review_commands.py` | `Modify` | הוספת `/pr autofix <pr_number>` עם HITL | `<= 140` |
| `services/mcp_server_service/tools_pr_autofix.py` | `Create` | כלי MCP #55 `pr_drift_autofix_suggest` | `<= 110` |
| `services/mcp_server_service/tools_registry_phase25.py` | `Create` | רישום כלי MCP לשלב 25 (#55–#59) | `<= 110` |
| `services/mcp_server_service/Dockerfile` | `Modify` | העתקת `pr_drift_autofix.py` ל-image | `<= 60` |
| `tests/test_pr_drift_webhook_autofix.py` | `Create` | בדיקות HMAC, dedup, comment marker, RBAC ו-MCP | `<= 180` |

## 3. אבטחה (Zero-Trust)
- **Strict HMAC Verification:** דחיית כל webhook ללא חתימת `X-Hub-Signature-256` תקינה.
- **No Unapproved Writes:** פרסום comment ל-GitHub או יצירת קובץ spec מחייבים HITL approval או `dry_run=True` בלבד.
- **No Secret Leakage:** סינון טוקנים (`GITHUB_TOKEN`, `ghp_`) מכל תגובה ואירוע Kafka.
