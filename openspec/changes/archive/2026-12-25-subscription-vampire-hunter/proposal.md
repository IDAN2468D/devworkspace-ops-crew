# Proposal — `subscription-vampire-hunter` (Phase 35A)

## Why
משתמשים וצוותים צוברים מנויי SaaS, סטרימינג, ענן, תקשורת וחדר כושר שמתייקרים בשקט או נשארים פעילים ללא שימוש. הוספת סוכן `#40` (`SubscriptionVampireAgent`) משלימה את `bills_radar` ו-`receipt_budget_sync` בזיהוי אוטומטי של חיובים חוזרים, חישוב שריפה שנתית ב-₪ והכנת טיוטות ביטול מאחורי שער HITL.

## What Changes
- הוספת `shared/schemas_phase35_subs.py`, נושא Kafka `TOPIC_SUBS_VAMPIRE_DETECTED = "subs.vampire.detected"`, ורישום RBAC עבור `subscription_vampire_audit`.
- הקמת מנוע `services/ops_agent_service/subscription_hunter.py` וסוכן `#40` (`SubscriptionVampireAgent`) ב-`agents_subscriptions.py` לזיהוי מנויים כפולים, קפיצות מחיר (`>10%`), סיום תקופות ניסיון ובידוד `tenant_id` ב-SQLite (`CREATE TABLE IF NOT EXISTS`).
- הוספת כלי MCP `#78` (`subscription_vampire_audit`, `77 -> 78`) ב-`tools_subscriptions.py` ו-`tools_registry_phase35.py`.
- הוספת מדיניות ו-handler `subscription_cancel_draft` (`HIGH`, `allow_auto_approve: false`, `ttl_seconds: 900`) ב-`hitl_service`.
- הוספת פקודת טלגרם `/subs scan|list|burn|cancel` ב-`services/notification_service/services/subs_commands.py`.

## Impact & Guardrails
- תקרת `<= 200 LOC` לכל מודול Python תחת `services/`, `shared/`, `evals/`.
- אפס עריכות ב-`app/` (`git diff --name-only app/` ריק).
- בידוד `<untrusted_data source="subs_statement">` ומיסוך PII/PAN לפני ניתוח.
- אפס שליחה או ביטול אוטומטי (`allow_auto_approve: false`).
