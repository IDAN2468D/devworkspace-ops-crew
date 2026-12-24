# Proposal — `agui-a2a-live-handoff` (Phase 30A)

## Why
לפרויקט `devworkspace-ops-crew` יש כיום שני פרוטוקולים מרכזיים הפועלים בנפרד ב-`api-gateway`:
1. **`A2A v1.0.1`** (`services/api_gateway/a2a_router.py` + `a2a_client_mesh.py`) לניהול מחזור חיי משימות בין סוכנים (`submitted` → `working` → `input-required` → `completed`).
2. **`AG-UI` / `A2UI`** (`services/api_gateway/ag_ui_router.py` + `web/control-plane/`) להזרמת SSE ומשטחים דקלרטיביים ל-Control Plane.

נכון ל-Phase 29, אין גשר חי שמחבר בין השניים: כאשר סוכן מומחה (כגון `IncidentSREAgent` או `AppSecTriageAgent`) מעביר משימה דרך `A2A` או עוצר במצב `input-required`, המפעיל ב-Control Plane אינו רואה בזמן אמת את שרשרת ה-Handoff ואת ה-`mcp_provenance` (אילו כלי MCP נקראו ובאילו פרמטרים), ואינו יכול לערוך את הפרמטרים של ה-Interrupt ישירות מה-UI ולהמשיך את אותו `task_id` בצורה מבוקרת.

מטרת השינוי (**Phase 30A — MCP `#70` `agui_a2a_handoff_bridge`**) היא לחבר את `A2A` ו-`AG-UI` לזרימת SSE מאוחדת, שקופה ומאובטחת עם עריכת פרמטרים והמשכת משימה תחת שער HITL v2.

## What Changes
- **סכמות משותפות, Kafka ו-RBAC (`shared/`):**
  - יצירת `shared/schemas_phase30_handoff.py` (`<= 110 LOC`) עבור `MCPProvenanceRecord`, `A2AHandoffEvent`, `AGUIResumeInterruptRequest`, ו-`AGUIResumeInterruptResponse`.
  - הוספת שני נושאי Kafka ל-`shared/events_topics.py`:
    - `TOPIC_AGUI_A2A_HANDOFF = "agui.a2a.handoff.emitted"`
    - `TOPIC_AGUI_A2A_RESUMED = "agui.a2a.interrupt.resumed"`
  - רישום `agui_a2a_handoff_bridge` ב-`shared/rbac_matrix.py` (`viewer` לקריאה בלבד ב-`inspect_handoffs`; `developer`/`admin` ל-`propose_resume_draft` ו-`resume`).
- **גשר `AG-UI ↔ A2A` ב-API Gateway (`services/api_gateway/`):**
  - יצירת `services/api_gateway/ag_ui_a2a_bridge.py` (`<= 180 LOC`) החושף:
    - `POST /api/v1/ag-ui/a2a/stream`: הזרמת אירועי SSE מסוג `A2A_HANDOFF`, `MCP_PROVENANCE`, `A2UI_SURFACE_UPDATE` ו-`HITL_INTERRUPT` (מסוננים דרך `sanitize_a2ui_surface`).
    - `POST /api/v1/ag-ui/a2a/tasks/{task_id}/resume`: המשכת משימת A2A הנמצאת במצב `input-required` עם פרמטרים ערוכים (`edited_params`), אימות `tenant_id` (Anti-Spoofing), ניקוי XSS/HTML והגנת Pre-LLM/PII, ופרסום אירוע `agui.a2a.interrupt.resumed`.
  - חיווט הנתב ב-`services/api_gateway/main.py`.
- **כלי MCP `#70`, מדיניות HITL ו-Control Plane UI:**
  - יצירת `services/mcp_server_service/tools_agui_a2a_bridge.py` (`<= 140 LOC`) ו-`services/mcp_server_service/tools_registry_phase30.py` (`<= 90 LOC`), וחיבור ל-`tools_registry.py` (`69 -> 70` כלי MCP).
  - הוספת מדיניות `a2a_interrupt_resume` ב-`services/hitl_service/policies.yaml` (`risk_level: HIGH`, `allow_auto_approve: false`, `ttl_seconds: 900`).
  - הרחבת `web/control-plane/` להצגת כרטיס Handoff Timeline, תגיות `mcp_provenance`, וטופס עריכת פרמטרים דקלרטיבי (JSON בלבד) להמשכת `input-required`.

## Capabilities
### New Capabilities
- `agui-a2a-live-handoff`: הזרמת Handoff ו-`mcp_provenance` חיה בין `A2A v1.0.1` ל-`AG-UI` ב-Control Plane, כולל עצירת `input-required`, עריכת פרמטרים מאומתת והמשכת אותו `task_id` תחת HITL ו-Tenant Isolation.

## Non-Goals / Out of Scope
- **אין לגעת ב-`app/`** (המונולית המורשת קפואה לחלוטין).
- אין לאפשר המשכת משימת A2A במצב `HIGH`/`CRITICAL` ללא אימות RBAC ושער HITL (`allow_auto_approve: false`).
- אין הזרקת HTML גולמי או JavaScript לתוך משטחי `A2UI` ב-Control Plane.
- אין שינוי בחוזה הקיים של `/.well-known/agent-card.json` או `POST /api/v1/a2a/tasks`.

## Impact
- **שירותים מושפעים:** `shared/`, `services/api_gateway/`, `services/mcp_server_service/`, `services/hitl_service/`, `web/control-plane/`.
- **בדיקות והערכות:** `tests/test_phase30_agui_a2a_handoff.py` (`<= 195 LOC`) + תרחישי Eval דטרמיניסטיים ב-`evals/`.
