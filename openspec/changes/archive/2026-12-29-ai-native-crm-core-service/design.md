# Design: Phase 40 — AI-Native CRM Core Service (`ai-native-crm-core-service`)

## ארכיטקטורה וזרימת נתונים
```text
Telegram (/crm [pipeline | leads | deal | add | stage] או טקסט חופשי)
  │
  ▼
notification-service (crm_commands.py [escaped HTML Pipeline card])
  │  ├── Read-Only (pipeline / leads / deal / timeline / search)
  │  │      └──► ops-agent-service (Agent #47 CRMCorePipelineAgent, domain=crm_ops)
  │  │               │
  │  │               ▼
  │  │           mcp-server-service (MCP #86 crm_core_ops)
  │  │               │
  │  │               ▼
  │  │           crm-service (:8015 in K8s / :8016->8015 in Compose) ──► PostgreSQL (crm_db)
  │  │                                                                └──► Kafka (crm.lead.created / crm.deal.stage_changed / crm.activity.logged)
  │  │
  │  └── State-Changing (propose_create_lead [MEDIUM] / propose_stage_transition [HIGH/CRITICAL])
  │         └──► hitl-service (handlers_phase40.py + AuditLedgerSigner) ──► crm-service (:8015)
```

> **הערת פורטים חשובה (`docker-compose.yml`):** מכיוון ש-`search-service` כבר ממפה `"8015:8005"` ב-`docker-compose.yml`, שירות `crm-service` יאזין על פורט פנימי `8015` (ב-K8s ובקונטיינר) וימופה ב-Compose כ-`${CRM_SERVICE_HOST_PORT:-8016}:8015` למניעת התנגשות פורטים מקומית.

## מיפוי קבצים ומגבלת `<= 200 LOC`
כל מודול תחת `services/`, `shared/` ו-`evals/` חייב להישאר `<= 200 LOC` (נאכף ע"י `scripts/check_line_limits.py`):

| קובץ | סטטוס | אחריות | תקרת LOC |
|---|---|---|---|
| `shared/schemas_phase40_crm.py` | **חדש** | סכמות Pydantic v2 (`DealStage`, `CRMCompany`, `CRMContact`, `CRMLead`, `CRMDeal`, `CRMActivity`, `CRMPipelineSummary`) | `<= 160` |
| `services/crm_service/config.py` | **חדש** | הגדרות שירות (`CRM_SERVICE_PORT=8015`, `CRM_DATABASE_URL`, `CRM_CRITICAL_DEAL_THRESHOLD=50000`) | `<= 60` |
| `services/crm_service/store.py` | **חדש** | שכבת אחסון מבודדת `tenant_id` (PostgreSQL / In-Memory CI Store) + ולידציית מעברי שלב | `<= 190` |
| `services/crm_service/main.py` | **חדש** | אפליקציית FastAPI (`GET /health`, `/api/v1/crm/{pipeline,leads,deals,timeline}`) + פרסום אירועי Kafka | `<= 185` |
| `services/crm_service/{Dockerfile,requirements.txt}` | **חדש** | אריזת המיקרוסרוויס וסנכרון ל-`docker-compose.yml` ו-`infra/k8s/base/` | Docker |
| `services/api_gateway/crm_proxy.py` | **חדש** | Proxy ל-`/api/v1/crm/*` עם אימות JWT, RBAC ו-`tenant_id` | `<= 120` |
| `services/mcp_server_service/tools_crm.py` | **חדש** | כלי MCP `#86` (`crm_core_ops`) + בידוד `<untrusted_data source="crm_notes">` + הצעות HITL | `<= 180` |
| `services/mcp_server_service/tools_registry_phase40.py` | **חדש** | רישום MCP `#86` ב-`TOOL_REGISTRY` (`85 -> 86`) + `check_phase40_tool_role` | `<= 75` |
| `services/hitl_service/handlers_phase40.py` | **חדש** | Handlers מאושרים ל-`crm_create_lead` (`MEDIUM`) ו-`crm_stage_transition` (`HIGH`/`CRITICAL`, `AuditLedgerSigner`) | `<= 160` |
| `services/ops_agent_service/agents_crm_ops.py` | **חדש** | סוכן `#47` (`CRMCorePipelineAgent`) + חיווט `crm_ops` ב-`domain_router.py` | `<= 130` |
| `services/notification_service/services/crm_commands.py` | **חדש** | פקודת טלגרם `/crm` + כרטיסי HTML מוגני XSS וכפתורי Inline | `<= 175` |
| `tests/test_phase40_crm_core.py` | **חדש** | בדיקות בידוד `tenant_id`, מעברי שלב, Prompt-Injection, RBAC + HITL, MCP `#86`, Agent `#47` ו-`/crm` | N/A |

## עקרונות Zero-Trust ואבטחה
- **Strict Tenant Isolation:** כל שאילתה או עדכון מסוננים קשיח לפי `tenant_id`; פנייה חוצת-tenant מחזירה `404` ללא חשיפת מידע.
- **Untrusted Notes Isolation:** טקסט חופשי מהערות לידים וסיכומי שיחות עובר escaping של `</untrusted_data>` ועיטוף ב-`<untrusted_data source="crm_notes">`.
- **High-Value Deal Protection:** סגירת עסקה (`won`/`lost`) או עסקה בסכום `>= 50,000` מחייבות `admin` ו-`HITL CRITICAL` (`allow_auto_approve=False`, `ttl=600s`, חתימת `AuditLedgerSigner`).
- **No Legacy Edits:** `git diff --name-only app/` חייב להישאר ריק.
