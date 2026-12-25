# Design — `saas-billing-and-entitlements` (Phase 35C)

## ארכיטקטורה וזרימת נתונים
```text
[Stripe/Billing Webhook (HMAC-SHA256)] ──► [billing_service :8014] ──► [Kafka: saas.quota.breached / saas.plan.updated]
                                                   ▲
[Telegram: /billing status|usage|override] ──► [MCP #80: saas_billing_entitlements]
                                                   │
                                                   └── (propose_plan_override) ──► [HITL: saas_plan_override (HIGH)]
```

## מיפוי קבצים ותקרת `<= 200 LOC`
| קובץ | פעולה | תקרת שורות צפויה | אחריות |
| :--- | :--- | :--- | :--- |
| `shared/schemas_phase35_billing.py` | חדש | `~130 LOC` | סכמות `PlanTier`, `TenantEntitlement`, `UsageMeterRecord`, `PlanOverrideRequest` |
| `services/billing_service/{config,entitlements,webhooks,main}.py` | חדש | `<= 185 LOC` כ"א | שירות `:8014` לניהול מסלולים, אכיפת `429`, Webhooks חתומים ו-`GET /health` |
| `services/billing_service/{Dockerfile,requirements.txt}` | חדש | Docker | אריזת המיקרוסרוויס וסנכרון ל-`docker-compose.yml` ו-`infra/k8s/base/` |
| `services/mcp_server_service/tools_billing.py` | חדש | `~145 LOC` | כלי MCP `#80` (`get_status`, `get_usage`, `check_quota`, `propose_plan_override`) |
| `services/hitl_service/policies.yaml` + `handlers_phase35.py` | עדכון | `<= 175 LOC` | מדיניות ו-handler ל-`saas_plan_override` (`HIGH`, `allow_auto_approve: false`) |
| `services/notification_service/services/billing_commands.py` | חדש | `~155 LOC` | פקודת `/billing` עם RBAC ל-`admin` ב-`override` ו-`try/except` מלא |
| `tests/test_phase35_billing_entitlements.py` | חדש | `~190 LOC` | בדיקות מכסות `429`, חתימת HMAC, Idempotency, HITL, MCP `#80` ו-`/billing` |
