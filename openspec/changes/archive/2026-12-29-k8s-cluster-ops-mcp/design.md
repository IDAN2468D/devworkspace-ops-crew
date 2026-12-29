# Design: Phase 39 — Kubernetes Cluster Ops MCP & Telegram `/k8s` (`k8s-cluster-ops-mcp`)

## ארכיטקטורה וזרימת נתונים
```text
Telegram (/k8s [status | pods | logs | events | restart | scale] או טקסט חופשי)
  │
  ▼
notification-service (k8s_commands.py [escaped HTML card + Inline buttons])
  │  ├── Read-Only (status / pods / logs / events / deployments)
  │  │      └──► ops-agent-service (Agent #46 KubernetesClusterOpsAgent, domain=k8s_ops)
  │  │               │
  │  │               ▼
  │  │           mcp-server-service (MCP #85 k8s_cluster_ops)
  │  │               │
  │  │               ▼
  │  │           k8s_cluster_client.py (In-Cluster K8s API / kubectl / CI Mock)
  │  │               └── ServiceAccount: k8s-ops-readonly (no secrets, allowlisted NS)
  │  │
  │  └── State-Changing (propose_restart [HIGH] / propose_scale [CRITICAL])
  │         └──► hitl-service (handlers_phase39.py + AuditLedgerSigner)
  │                  └── ServiceAccount: k8s-ops-mutator (patch deployments only)
```

## מיפוי קבצים ומגבלת `<= 200 LOC`
כל מודול תחת `services/`, `shared/` ו-`evals/` חייב להישאר `<= 200 LOC` (נאכף ע"י `scripts/check_line_limits.py`):

| קובץ | סטטוס | אחריות | תקרת LOC |
|---|---|---|---|
| `shared/schemas_phase39_k8s.py` | **חדש** | סכמות Pydantic v2 (`K8sOpsRequest`, `K8sPodSummary`, `K8sEventItem`, `K8sOpsResult`, קבועי תקרה ו-Allowlist) | `<= 140` |
| `services/mcp_server_service/k8s_cluster_client.py` | **חדש** | לקוח K8s תחום (`status`, `pods`, `logs`, `events`, `deployments`) + Mock דטרמיניסטי ל-CI + מיסוך סודות ועיטוף `<untrusted_data>` | `<= 185` |
| `services/mcp_server_service/tools_k8s_ops.py` | **חדש** | כלי MCP `#85` (`k8s_cluster_ops`) + RBAC + בידוד `tenant_id` + הצעות HITL | `<= 175` |
| `services/mcp_server_service/tools_registry_phase39.py` | **חדש** | רישום MCP `#85` ב-`TOOL_REGISTRY` (`84 -> 85` כלים) + `check_phase39_tool_role` | `<= 70` |
| `services/hitl_service/handlers_phase39.py` | **חדש** | Handlers מאושרים ל-`k8s_rollout_restart` (`HIGH`) ו-`k8s_scale_deployment` (`CRITICAL`, `1..5`, `AuditLedgerSigner`) | `<= 150` |
| `services/ops_agent_service/agents_k8s_ops.py` | **חדש** | סוכן `#46` (`KubernetesClusterOpsAgent`) + חיבור `k8s_ops` ב-`domain_router.py` | `<= 130` |
| `services/notification_service/services/k8s_commands.py` | **חדש** | פקודת טלגרם `/k8s` + פורמטר HTML מוגן XSS + כפתורי Inline | `<= 175` |
| `infra/k8s/base/rbac-k8s-ops.yaml` | **חדש** | `ServiceAccount` + `Role`/`RoleBinding` ל-namespaces המורשים בלבד (`0` הרשאות ל-`secrets`) | N/A |
| `tests/test_phase39_k8s_ops.py` | **חדש** | טסטי unit + RBAC + Namespace/Secret Deny + Prompt-Injection + HITL + Telegram `/k8s` | N/A |

## עקרונות Zero-Trust ואבטחה
- **Namespace & Resource Allowlist:** מותר לקרוא רק מ-`devworkspace-ops-crew`, `socialflow`, `wanderlust`, `default` ורק משאבי `pods`, `pods/log`, `events`, `deployments`. כל פנייה ל-`kube-system`, `secrets`, `configmaps`, `exec`, `delete` או `apply` נחסמת ב-`403`.
- **Untrusted Cluster Telemetry:** לוגים ואירועים מפודים יכולים להכיל קלט משתמש זדוני או טוקנים — לכן כל פלט עובר regex redaction לטוקנים/JWT/PII, escaping של תגי סגירה ועיטוף ב-`<untrusted_data source="k8s_cluster">`.
- **Separation of Duties ב-RBAC:** ל-`mcp-server-service` יש `Read-Only` בלבד; רק `hitl-service` מקבל הרשאת `patch` על `deployments` (restart annotation / scale subresource) לאחר אישור אנושי חתום.
- **No Legacy Edits:** `git diff --name-only app/` חייב להישאר ריק.
