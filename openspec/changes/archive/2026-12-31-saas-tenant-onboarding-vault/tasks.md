# Tasks — `saas-tenant-onboarding-vault` (Phase 31)

> **שער אישור קשיח (Human Gate):** אין להתחיל במימוש הקוד לפני אישור מפורש של המשתמש על `proposal.md`, `spec.md`, `design.md` ו-`tasks.md`.

## 1. סכמות משותפות, Kafka ו-RBAC
- [x] **1.1** יצירת `shared/schemas_phase31_saas.py` (`<= 140 LOC`) עם כל סכמות ה-Tenant, Invites ו-Vault Metadata.
- [x] **1.2** הוספת `TOPIC_SAAS_TENANT_PROVISIONED` ו-`TOPIC_SAAS_SECRET_ROTATED` ב-`shared/events_topics.py`, ורישום `saas_tenant_provision` ו-`saas_vault_manage` ב-`shared/rbac_matrix.py`.
  - **אימות:** `cmd /c uvx ruff check shared/`

## 2. מודלי DB, Alembic והצפנת BYOK Vault ב-`auth_service`
- [x] **2.1** יצירת `services/auth_service/tenant_models.py` (`<= 120 LOC`) ומיגרציית Alembic `services/auth_service/alembic/versions/002_saas_tenants_vault.py` (`<= 120 LOC`).
- [x] **2.2** יצירת `services/auth_service/vault_crypto.py` (`<= 110 LOC`) עם הצפנת `Fernet` פר-Tenant, מיסוך `masked_preview` ו-`fingerprint_sha256` (כולל הוספת `SAAS_VAULT_MASTER_KEY` ל-`.env.example` בלבד, ללא סודות אמיתיים).
  - **אימות:** `cmd /c uvx ruff check services/auth_service/`

## 3. נקודות קצה ל-Tenants, Invites, Vault ו-Gateway Proxy
- [x] **3.1** יצירת `services/auth_service/routers/tenants.py` (`<= 185 LOC`) ו-`services/auth_service/routers/vault.py` (`<= 185 LOC`), וחיווטם ב-`services/auth_service/main.py`.
- [x] **3.2** יצירת `services/api_gateway/tenants_vault_proxy.py` (`<= 120 LOC`) וחיווטו ב-`services/api_gateway/main.py`.
  - **אימות:** `cmd /c uvx ruff check services/auth_service/ services/api_gateway/`

## 4. כלי MCP `#72–#73` ומדיניות HITL
- [x] **4.1** יצירת `services/mcp_server_service/tools_saas_tenant.py` (`<= 165 LOC`) ו-`services/mcp_server_service/tools_registry_phase31.py` (`<= 110 LOC`), וחיבור ב-`tools_registry.py` (`71 -> 73`).
- [x] **4.2** הוספת מדיניות `saas_secret_rotate` (`HIGH`, `allow_auto_approve: false`, `ttl_seconds: 900`) ל-`services/hitl_service/policies.yaml`.
  - **אימות:** `cmd /c uvx ruff check services/mcp_server_service/`

## 5. בדיקות, Evals ואימות שערים מלא
- [x] **5.1** יצירת `tests/test_phase31_saas_tenant_vault.py` (`<= 195 LOC`), עדכון ספירת כלי ה-MCP בבדיקות הרגרסיה (`71 -> 73`), והוספת תרחישי Eval דטרמיניסטיים ב-`evals/datasets/`.
- [x] **5.2** הרצת כל שערי האימות מה-`AGENTS.md`:
  - `cmd /c python scripts/check_line_limits.py`
  - `cmd /c uvx ruff check .`
  - `cmd /c uv run --with-requirements requirements.txt pytest tests/ -v`
  - `cmd /c uv run --with-requirements requirements.txt python -m evals.runner --mode deterministic --strict`
  - `cmd /c docker compose config -q`
  - `openspec validate --all --strict`
