# Design — `agui-a2a-live-handoff` (Phase 30A)

## ארכיטקטורה וזרימת נתונים
```text
[OpsSupervisor / Specialist Agent]
        │ (A2A task + MCP provenance)
        ▼
[api-gateway: ag_ui_a2a_bridge.py] ──► sanitize_a2ui_surface() ──► SSE (A2A_HANDOFF / MCP_PROVENANCE / HITL_INTERRUPT)
        │                                                                      │
        ├─► Kafka: agui.a2a.handoff.emitted                                    ▼
        │                                                          [web/control-plane/ UI]
        │                                                       (Live Handoff Timeline + Edit Params)
        │                                                                      │
        ▼ (POST /api/v1/ag-ui/a2a/tasks/{task_id}/resume) ◄────────────────────┘
[RBAC + Tenant Check + HITL v2 Policy: a2a_interrupt_resume]
        │
        ▼
[a2a_router.update_a2a_task_status()] ──► Kafka: agui.a2a.interrupt.resumed
```

## מיפוי קבצים ותקרת `<= 200 LOC`
| קובץ | פעולה | תקרת שורות צפויה | אחריות |
| :--- | :--- | :--- | :--- |
| `shared/schemas_phase30_handoff.py` | חדש | `~95 LOC` | סכמות Pydantic: `MCPProvenanceRecord`, `A2AHandoffEvent`, `AGUIResumeInterruptRequest`, `AGUIResumeInterruptResponse` |
| `shared/events_topics.py` | עדכון | `<= 160 LOC` | הוספת `TOPIC_AGUI_A2A_HANDOFF` ו-`TOPIC_AGUI_A2A_RESUMED` ל-`ALL_TOPICS` |
| `shared/rbac_matrix.py` | עדכון | `<= 195 LOC` | רישום `agui_a2a_handoff_bridge` לפי תפקידים |
| `services/api_gateway/ag_ui_a2a_bridge.py` | חדש | `~175 LOC` | נקודות קצה `/api/v1/ag-ui/a2a/stream` ו-`/resume`, אינטגרציה עם `a2a_router` ו-`sanitize_a2ui_surface` |
| `services/api_gateway/main.py` | עדכון | `<= 150 LOC` | חיווט `create_ag_ui_a2a_bridge_router(settings, event_bus)` |
| `services/mcp_server_service/tools_agui_a2a_bridge.py` | חדש | `~135 LOC` | מימוש MCP Tool `#70` (`inspect_handoffs`, `emit_provenance`, `propose_resume_draft`) |
| `services/mcp_server_service/tools_registry_phase30.py` | חדש | `~75 LOC` | רישום כלי MCP של Phase 30 (`#70`, ובהמשך `#71`) |
| `services/mcp_server_service/tools_registry.py` | עדכון | `<= 200 LOC` | צירוף `PHASE30_TOOL_SPECS` ל-`TOOL_REGISTRY` (`69 -> 70`) |
| `services/hitl_service/policies.yaml` | עדכון | YAML | הוספת `a2a_interrupt_resume` (`HIGH`, `allow_auto_approve: false`, `ttl_seconds: 900`) |
| `web/control-plane/` | עדכון | מודולרי | הצגת כרטיס Handoff + `mcp_provenance` + טופס עריכת פרמטרים דקלרטיבי |
| `tests/test_phase30_agui_a2a_handoff.py` | חדש | `~190 LOC` | בדיקות יחידה ואינטגרציה ל-SSE, Resume, Tenant Isolation, RBAC, XSS ו-MCP `#70` |

## אבטחה, Guardrails ו-Observability
- **Zero-Trust / Anti-Spoofing:** חילוץ `role` ו-`tenant_id` מתבצע דרך אותו מנגנון JWT של `a2a_router._extract_a2a_identity`.
- **XSS / A2UI Sanitization:** כל שדה המוזרם ל-Control Plane עובר `sanitize_a2ui_surface()` (חסימת תגיות HTML, `javascript:`, ו-`on*=` attributes).
- **HITL v2 Enforcement:** פעולת `resume` ו-`propose_resume_draft` חסומות ל-Auto-Approve (`allow_auto_approve: false`), ומתועדות כ-Artifact עם ה-diff של `edited_params`.
- **אפס שינויים ב-`app/`:** המונולית המורשת לא נערכת כלל.
