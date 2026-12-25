# Proposal — `saas-tenant-onboarding-vault` (Phase 31)

## Why
לפרויקט `devworkspace-ops-crew` קיימת כיום תשתית בסיסית של `TenantContext` ו-RBAC (`shared/rbac.py`), אך בפועל `tenant_id` מתפקד כ-claim סטטי בלבד ב-JWT, וכל מפתחות האינטגרציות (`GOOGLE_API_KEY`, `GITHUB_TOKEN`, `TELEGRAM_BOT_TOKEN`, `STRIPE_API_KEY` וכו') מוגדרים גלובלית ב-`.env` למשתמש יחיד.

כדי להפוך את הפרויקט למוצר **Multi-Tenant SaaS** אמיתי (שלב ראשון בתוכנית Phases 31–35), נדרשת תשתית Self-Service Onboarding המאפשרת לכל לקוח/ארגון לפתוח Workspace מבודד, להזמין חברי צוות לפי תפקיד (`owner`, `admin`, `developer`, `viewer`), ולשמור מפתחות BYOK מוצפנים ב-Vault ייעודי פר-Tenant (`Fernet` / `AES-GCM`) מבלי לחשוף plaintext בלוגים, ב-API או בין לקוחות.

מטרת השינוי (**Phase 31 — MCP `#72` `saas_tenant_provision` ו-`#73` `saas_vault_manage`**) היא להקים את שכבת ה-Multi-Tenant Provisioning וה-BYOK Secrets Vault בתוך `services/auth_service/`, לחשוף אותה דרך `api-gateway` ו-`mcp-server-service`, ולאכוף עליה RBAC, בידוד Tenant קשיח ושער HITL v2 לפעולות רוטציה ומחיקת סודות.

## What Changes
- **סכמות משותפות, Kafka ו-RBAC (`shared/`):**
  - יצירת `shared/schemas_phase31_saas.py` (`<= 140 LOC`) עבור `TenantCreateRequest`, `TenantRecord`, `TenantInviteRequest`, `TenantInviteRecord`, `VaultSecretUpsertRequest`, `VaultSecretMetadata` ו-`VaultRotateRequest`.
  - הוספת שני נושאי Kafka ל-`shared/events_topics.py`:
    - `TOPIC_SAAS_TENANT_PROVISIONED = "saas.tenant.provisioned"`
    - `TOPIC_SAAS_SECRET_ROTATED = "saas.secret.rotated"`
  - רישום `saas_tenant_provision` ו-`saas_vault_manage` ב-`shared/rbac_matrix.py` (`viewer` לקריאת מטא-דאטה בלבד; `developer`/`admin` ל-Provisioning ולהצעות HITL; `admin` לאישור רוטציה/מחיקה).
- **שכבת Multi-Tenant & BYOK Vault ב-`services/auth_service/`:**
  - יצירת `services/auth_service/tenant_models.py` (`<= 120 LOC`) ומיגרציית Alembic `services/auth_service/alembic/versions/002_saas_tenants_vault.py` (`<= 120 LOC`) עבור 4 טבלאות: `tenants`, `tenant_members`, `tenant_invites`, `tenant_secrets`.
  - יצירת `services/auth_service/vault_crypto.py` (`<= 110 LOC`) להצפנה ופענוח סימטריים (`Fernet` עם מפתח `SAAS_VAULT_MASTER_KEY` וגזירת מפתח פר-Tenant, כולל מיסוך תצוגה `sk-***1234` ו-Fingerprint `SHA-256`).
  - יצירת `services/auth_service/routers/tenants.py` (`<= 185 LOC`) החושף:
    - `POST /api/v1/tenants` — יצירת Workspace חדש ושיוך היוצר כ-`owner`.
    - `GET /api/v1/tenants/{tenant_id}` — שליפת פרטי Workspace וחברי צוות (בבידוד Tenant).
    - `POST /api/v1/tenants/{tenant_id}/invites` ו-`POST /api/v1/tenants/invites/{invite_token}/accept` — הזמנת חברי צוות עם TTL של `72h`.
  - יצירת `services/auth_service/routers/vault.py` (`<= 185 LOC`) החושף:
    - `PUT /api/v1/tenants/{tenant_id}/secrets` — שמירת סוד BYOK מוצפן (החזרת מטא-דאטה ממוסך בלבד).
    - `GET /api/v1/tenants/{tenant_id}/secrets` — רשימת סודות ממוסכים (`provider`, `masked_preview`, `key_version`, `updated_at` — אפס plaintext).
    - `POST /api/v1/tenants/{tenant_id}/secrets/{provider}/rotate` ו-`DELETE /api/v1/tenants/{tenant_id}/secrets/{provider}` — מחייבים אישור HITL (`saas_secret_rotate`) ופרסום `saas.secret.rotated`.
  - חיווט הנתבים ב-`services/auth_service/main.py` ו-Proxy ב-`services/api_gateway/`.
- **כלי MCP `#72–#73` ומדיניות HITL:**
  - יצירת `services/mcp_server_service/tools_saas_tenant.py` (`<= 165 LOC`) ו-`services/mcp_server_service/tools_registry_phase31.py` (`<= 110 LOC`), וצירוף ל-`tools_registry.py` (`71 -> 73` כלי MCP).
  - הוספת מדיניות `saas_secret_rotate` ב-`services/hitl_service/policies.yaml` (`risk_level: HIGH`, `allow_auto_approve: false`, `ttl_seconds: 900`).

## Capabilities
### New Capabilities
- `saas-tenant-onboarding-vault`: הקמת Workspaces רב-לקוחות, ניהול הזמנות וחברי צוות, ו-BYOK Secrets Vault מוצפן פר-Tenant עם בידוד קשיח, מיסוך מלא, כלי MCP `#72–#73` ושער HITL לרוטציה ומחיקה.

## Non-Goals / Out of Scope
- **אין לגעת ב-`app/`** (המונולית המורשת קפואה לחלוטין לתאימות לאחור).
- אין לממש בשלב זה מסלולי מנוי או סליקת Stripe (מטופל ב-Phase 32 `saas-billing-and-entitlements`).
- אין לממש בשלב זה טבלאות CRM או Kanban UI (מטופלים ב-Phases 33–35).
- לעולם אין להחזיר ערך סוד מפוענח (plaintext) ב-API חיצוני, בפלט כלי MCP, באירועי Kafka או בלוגים.
- אין לשבור חוזים קיימים של `/auth/*`, `/token-exchange` או כלי MCP `#1–#71`.

## Impact
- **שירותים מושפעים:** `shared/`, `services/auth_service/`, `services/api_gateway/`, `services/mcp_server_service/`, `services/hitl_service/`.
- **בדיקות והערכות:** `tests/test_phase31_saas_tenant_vault.py` (`<= 195 LOC`) + תרחישי Eval דטרמיניסטיים ב-`evals/datasets/`.
