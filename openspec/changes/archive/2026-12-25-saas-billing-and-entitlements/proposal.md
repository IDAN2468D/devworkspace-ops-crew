# Proposal — `saas-billing-and-entitlements` (Phase 35C)

## Why
בהמשך ישיר ל-Phase 31 (`saas-tenant-onboarding-vault`), הפיכת `devworkspace-ops-crew` לפלטפורמת SaaS מסחרית דורשת שכבת מסלולים (`Free / Pro / Enterprise`), אכיפת מכסות קריאות MCP וטוקנים פר-Tenant, סנכרון Webhooks חתום (Stripe-ready), ושער HITL לכל חריגה או שדרוג ידני.

## What Changes
- הוספת `shared/schemas_phase35_billing.py`, נושאי Kafka `TOPIC_SAAS_QUOTA_BREACHED = "saas.quota.breached"` ו-`TOPIC_SAAS_PLAN_UPDATED = "saas.plan.updated"`, ורישום RBAC עבור `saas_billing_entitlements`.
- הקמת מיקרוסרוויס `:8014` (`services/billing_service/`) עם ניהול מסלולים, מונה שימוש מבודד `tenant_id` ב-SQLite/PostgreSQL (`CREATE TABLE IF NOT EXISTS`), אימות חתימת HMAC-SHA256 ל-Webhooks עם Idempotency, וחסימת `429 QUOTA_EXCEEDED`.
- הוספת כלי MCP `#80` (`saas_billing_entitlements`, `79 -> 80`) ב-`tools_billing.py` ו-`tools_registry_phase35.py`.
- הוספת מדיניות ו-handler `saas_plan_override` (`HIGH`, `allow_auto_approve: false`, `ttl_seconds: 900`) ב-`hitl_service`.
- הוספת פקודת טלגרם `/billing status|usage|override` ב-`services/notification_service/services/billing_commands.py`.

## Impact & Guardrails
- תקרת `<= 200 LOC` לכל מודול Python, אפס עריכות ב-`app/`.
- אפס אחסון פרטי כרטיס אשראי (PCI-free — מזהי `customer_id`/`plan_tier` בלבד).
- אימות חתימת Webhook חובה ו-Idempotency מלא על `event_id`.
