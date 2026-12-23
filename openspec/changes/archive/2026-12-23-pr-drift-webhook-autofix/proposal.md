# Proposal — `pr-drift-webhook-autofix`

## Why
ב-PR #77 נוסף `autonomous-pr-spec-drift-reviewer` שסורק Pull Requests באופן מתוזמן או ידני (`/pr`). אולם כבר קיים במערכת `webhook_ingestion_service` וגם `services/api_gateway/webhooks_github.py`.
מטרת השינוי היא לסגור את הפער ולהפוך את ביקורת ה-OpenSpec Drift לאוטונומית בזמן אמת:
1. קבלת אירועי GitHub `pull_request` (`opened`, `synchronize`, `reopened`) בזמן אמת עם אימות HMAC (`X-Hub-Signature-256`) ו-deduplication.
2. הרצה מיידית של `pr_drift_reviewer` ופרסום סיכום OpenSpec Drift מסודר כ-comment ישירות ב-PR ב-GitHub (Idempotent — עדכון comment קיים במקום הצפת PR).
3. שליחת התראת טלגרם עם כפתור **HITL** שמייצר הצעת `spec.md` delta מתוקנת כשמזוהה drift, וחשיפת כלי MCP #55 (`pr_drift_autofix_suggest`).

## What Changes
- **סכמות משותפות, Kafka ו-RBAC (`shared/`):**
  - יצירת `shared/schemas_pr_autofix.py` (`<= 85 LOC`) עבור `PRWebhookTrigger`, `PRDriftCommentPayload`, `PRSpecAutofixSuggestion`.
  - הוספת `TOPIC_PR_DRIFT_WEBHOOK_EVALUATED = "pr.drift.webhook.evaluated"` ל-`shared/events_topics.py`.
  - רישום `pr_drift_autofix_suggest` ב-`shared/rbac_matrix.py` (Read-Only ל-suggestion, `admin` + HITL לפרסום תיקון/comment).
- **חיווט GitHub Webhook בזמן אמת (`services/api_gateway/` + `services/scheduler_service/`):**
  - יצירת `services/scheduler_service/pr_drift_autofix.py` (`<= 165 LOC`) המייצר תגובת PR ב-Markdown (עם marker מזהה ל-idempotency) ומציע `spec.md` delta מובנה.
  - הוספת hook קצר ב-`services/api_gateway/webhooks_github.py` (`<= 200 LOC`) שמפנה אירועי `pull_request` ל-`pr_drift_autofix` ומפרסם ל-Kafka.
- **כלי MCP #55 (`services/mcp_server_service/`):**
  - יצירת `tools_pr_autofix.py` (`<= 110 LOC`) ורישום ב-`tools_registry_phase25.py` (`<= 100 LOC`).
- **כפתור HITL בטלגרם (`services/notification_service/services/`):**
  - הרחבת `pr_review_commands.py` (`<= 140 LOC`) עם פקודת `/pr autofix <pr_number>` המייצרת בקשת HITL מסודרת.

## Capabilities
### New Capabilities
- `pr-drift-webhook-autofix`: אימות GitHub PR webhooks בזמן אמת, פרסום/עדכון comment של OpenSpec Drift ב-PR, יצירת הצעת `spec.md` delta מוגנת ב-HITL, וכלי MCP #55 (`pr_drift_autofix_suggest`).

## Non-Goals / Out of Scope
- **אין לגעת ב-`app/`** (המונולית המורשת קפואה לחלוטין).
- אין דחיפת commits אוטומטית לענף ה-PR ללא אישור אנושי מפורש (HITL בלבד).
- אין החלפה של `CodeRabbit` או `Context7` — הפיצ'ר רץ במקביל אליהם ומתמקד אך ורק ב-OpenSpec Drift ו-200 LOC compliance.

## Impact
- **שירותים מושפעים:** `shared/`, `services/api_gateway/`, `services/scheduler_service/`, `services/mcp_server_service/`, `services/notification_service/`.
- **בדיקות:** הוספת `tests/test_pr_drift_webhook_autofix.py` (`<= 180 LOC`).
