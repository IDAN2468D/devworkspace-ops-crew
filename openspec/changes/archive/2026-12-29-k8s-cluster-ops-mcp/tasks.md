# Tasks: Phase 39 — Kubernetes Cluster Ops MCP & Telegram `/k8s` (`k8s-cluster-ops-mcp`)

> **Human Gate:** יש לאשר את `proposal.md`, `spec.md`, `design.md` ו-`tasks.md` לפני התחלת מימוש קוד.

- [x] **1. יצירת סכמות `shared/schemas_phase39_k8s.py` (`<= 140 LOC`)**
  - הגדרת `K8sOpsRequest`, `K8sPodSummary`, `K8sEventItem`, `K8sOpsResult`, `ALLOWED_NAMESPACES`, `DENIED_RESOURCES` וקבועי תקרה (`MAX_LOG_LINES=100`, `MAX_ITEMS=30`, `MAX_TIMEOUT_SECONDS=15`, `SCALE_MIN=1`, `SCALE_MAX=5`).
  - **אימות:** `uv run --with ruff ruff check shared/schemas_phase39_k8s.py`

- [x] **2. יצירת לקוח האשכול `services/mcp_server_service/k8s_cluster_client.py` (`<= 185 LOC`)**
  - מימוש `status`, `pods`, `logs`, `events`, `deployments` מעל K8s in-cluster API / `kubectl` ו-Mock דטרמיניסטי ל-CI.
  - אכיפת `ALLOWED_NAMESPACES`, חסימת `kube-system`/`secrets`/`configmaps`/`exec`/`delete`/`apply` (`403`), מיסוך טוקנים/JWT/PII ועיטוף `<untrusted_data source="k8s_cluster">`.
  - **אימות:** `uv run --with ruff ruff check services/mcp_server_service/k8s_cluster_client.py`

- [x] **3. יצירת MCP Tool `#85` (`tools_k8s_ops.py` + `tools_registry_phase39.py`)**
  - מימוש `k8s_cluster_ops` (`status`, `pods`, `logs`, `events`, `deployments`, `propose_restart`, `propose_scale`), בידוד `tenant_id`, ו-RBAC (`viewer` קריאה בלבד, `operator+` ל-`propose_restart`, `admin` בלבד ל-`propose_scale`).
  - חיבור ל-`TOOL_REGISTRY` (`84 -> 85` כלים).
  - **אימות:** `uv run python scripts/check_line_limits.py`

- [x] **4. יצירת HITL Handlers `services/hitl_service/handlers_phase39.py` (`<= 150 LOC`)**
  - רישום `k8s_rollout_restart` (`HIGH`) ו-`k8s_scale_deployment` (`CRITICAL`, `1..5`, `allow_auto_approve=False`, `ttl_seconds=600`) עם חתימת `AuditLedgerSigner` ו-`dry_run_preview`.
  - **אימות:** `uv run --with ruff ruff check services/hitl_service/handlers_phase39.py`

- [x] **5. יצירת Agent `#46` (`agents_k8s_ops.py`), פקודת `/k8s` (`k8s_commands.py`) ו-RBAC (`infra/k8s/base/rbac-k8s-ops.yaml`)**
  - חיבור `KubernetesClusterOpsAgent` ל-`domain_router.py` (`k8s_ops`) לטקסט חופשי של תקלות פודים ו-`k3s`.
  - הוספת `/k8s` בראוטר הטלגרם עם כרטיסי HTML מוגני XSS וכפתורי Inline (`🔄 רענן`, `♻️ הצע Restart`).
  - יצירת מניפסט RBAC מינימלי ללא גישה ל-`secrets`.
  - **אימות:** `uv run --with ruff ruff check services/ops_agent_service/agents_k8s_ops.py services/notification_service/services/k8s_commands.py`

- [x] **6. כתיבת טסטים `tests/test_phase39_k8s_ops.py`, אימות שערים מלא ופריסה ב-`k3s`**
  - כיסוי: `status`/`pods`/`logs`/`events`, חסימת `kube-system`/`secrets` (`403`), תקרת לוגים וסקייל (`400`), מיסוך סודות וניטרול Prompt Injection, RBAC + HITL `HIGH`/`CRITICAL`, Agent `#46` ופקודת `/k8s`.
  - **אימות סופי:**
    ```powershell
    openspec validate --all --strict
    uv run python scripts/check_line_limits.py
    git diff --name-only app/
    uv run --with ruff ruff check .
    uv run --with-requirements requirements.txt --with pytest --with pytest-asyncio pytest tests/test_phase39_k8s_ops.py -q
    ```
