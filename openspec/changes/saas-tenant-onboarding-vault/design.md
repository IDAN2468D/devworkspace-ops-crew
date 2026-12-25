# Design — `saas-tenant-onboarding-vault` (Phase 31)

## ארכיטקטורה וזרימת נתונים
```text
[Client / Control Plane / MCP Tool #72-#73]
        │ (JWT + X-Tenant-ID)
        ▼
[api-gateway: tenants_vault_proxy.py] ──► RBAC + Anti-Spoofing Tenant Check
        │
        ▼
[auth-service (:8001)]
  ├── routers/tenants.py  ──► DB (tenants, tenant_members, tenant_invites) ──► Kafka: saas.tenant.provisioned
  └── routers/vault.py    ──► vault_crypto.py (Fernet + HKDF/PBKDF2 per-tenant)
                                  │
                                  ├── PUT/GET ──► DB (tenant_secrets: ciphertext + masked_preview only)
                                  └── ROTATE/DELETE ──► HITL Policy: saas_secret_rotate (HIGH, no auto-approve)
                                                           └──► Kafka: saas.secret.rotated
```

## מיפוי קבצים ותקרת `<= 200 LOC`
| קובץ | פעולה | תקרת שורות צפויה | אחריות |
| :--- | :--- | :--- | :--- |
| `shared/schemas_phase31_saas.py` | חדש | `~130 LOC` | סכמות Pydantic: `TenantCreateRequest`, `TenantRecord`, `TenantInviteRequest`, `VaultSecretUpsertRequest`, `VaultSecretMetadata`, `VaultRotateRequest` |
| `shared/events_topics.py` | עדכון | `<= 170 LOC` | הוספת `TOPIC_SAAS_TENANT_PROVISIONED` ו-`TOPIC_SAAS_SECRET_ROTATED` ל-`ALL_TOPICS` |
| `shared/rbac_matrix.py` | עדכון | `<= 198 LOC` | רישום `saas_tenant_provision` ו-`saas_vault_manage` לפי תפקידים |
| `services/auth_service/tenant_models.py` | חדש | `~115 LOC` | מודלי SQLAlchemy (`TenantModel`, `TenantMemberModel`, `TenantInviteModel`, `TenantSecretModel`) על `AuthBase` |
| `services/auth_service/alembic/versions/002_saas_tenants_vault.py` | חדש | `~115 LOC` | מיגרציית Alembic המשורשרת מ-`001_initial_schema.py` ליצירת 4 הטבלאות |
| `services/auth_service/vault_crypto.py` | חדש | `~105 LOC` | הצפנת `Fernet` מבוססת `SAAS_VAULT_MASTER_KEY` + מלח `tenant_id`, מיסוך תצוגה ו-`SHA-256` fingerprint |
| `services/auth_service/routers/tenants.py` | חדש | `~180 LOC` | נקודות קצה `POST/GET /api/v1/tenants*` והזמנות צוות עם TTL `72h` |
| `services/auth_service/routers/vault.py` | חדש | `~180 LOC` | נקודות קצה `PUT/GET/POST/DELETE /api/v1/tenants/{id}/secrets*` עם שער HITL לרוטציה/מחיקה |
| `services/auth_service/main.py` | עדכון | `<= 110 LOC` | חיווט `tenants_router` ו-`vault_router` וייבוא `tenant_models` לפני `init_auth_db()` |
| `services/api_gateway/tenants_vault_proxy.py` | חדש | `~120 LOC` | ניתוב `/api/v1/tenants/*` ל-`auth_service` עם אימות JWT + Anti-Spoofing `X-Tenant-ID` |
| `services/mcp_server_service/tools_saas_tenant.py` | חדש | `~160 LOC` | מימוש MCP `#72` (`saas_tenant_provision`) ו-`#73` (`saas_vault_manage`) |
| `services/mcp_server_service/tools_registry_phase31.py` | חדש | `~105 LOC` | רישום סכמות כלי MCP של Phase 31 (`71 -> 73`) |
| `services/mcp_server_service/tools_registry.py` | עדכון | `<= 200 LOC` | צירוף `PHASE31_TOOL_SPECS` ל-`TOOL_REGISTRY` |
| `services/hitl_service/policies.yaml` | עדכון | YAML | הוספת מדיניות `saas_secret_rotate` (`HIGH`, `allow_auto_approve: false`, `ttl_seconds: 900`) |
| `tests/test_phase31_saas_tenant_vault.py` | חדש | `~190 LOC` | בדיקות Provisioning, Invites, Tenant Isolation, Encryption-at-Rest, Zero-Plaintext, HITL ו-MCP `#72–#73` |

## אבטחה, Guardrails ו-Observability
- **Zero-Plaintext Guarantee:** `VaultSecretMetadata` אינו מכיל שדה `secret_value`; ערכי סודות לעולם אינם מודפסים בלוגים, לא נכתבים לאירועי Kafka ולא מוחזרים ב-API או ב-MCP.
- **Per-Tenant Cryptographic Isolation:** מפתח ההצפנה נגזר מ-`SAAS_VAULT_MASTER_KEY` + `tenant_id` (HKDF/SHA-256) כך ש-ciphertext של Tenant A אינו ניתן לפענוח תחת הקשר של Tenant B.
- **Anti-Spoofing & RBAC:** חברות ב-Tenant נבדקת מול `tenant_members` (ולא רק לפי כותרת `X-Tenant-ID`), ותפקיד `viewer` חסום לכל פעולת כתיבה או רוטציה.
- **HITL v2 Enforcement:** פעולות `rotate` ו-`delete` על סודות חסומות ל-Auto-Approve (`allow_auto_approve: false`) תחת `saas_secret_rotate`.
- **אפס שינויים ב-`app/`:** המונולית המורשת נשמרת שלמה ללא עריכות.
