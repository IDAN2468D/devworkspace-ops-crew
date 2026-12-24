# Proposal — `notebooklm-v2-workspace-actions`

## Why
ב-Phase 28 הושלם חיבור ה-Read-Only הראשון ל-NotebookLM (`notebooklm-deep-research-bridge`, MCP `#66` + `/nb ask`), אך כרגע אין דרך לבחור מחברת ספציפית מתוך רשימת המחברות, להוסיף מקורות חדשים (מאמרים/YouTube) מהטלגרם, להפיק Audio Overview לנהיגה, או לשמור תובנות כהערה קבועה במחברת.
מטרת השינוי (**NotebookLM v2**, **MCP `#69` — `notebooklm_workspace_actions`**) היא להרחיב את האינטגרציה עם 4 פעולות שימושיות תחת ארכיטקטורת Zero-Trust קשיחה: `list` כ-Read-Only, ו-`add_source`, `audio`, `note` תחת **שער HITL חובה** (`allow_auto_approve: false`).

## What Changes
- **סכמות משותפות, Kafka ו-RBAC (`shared/`):**
  - יצירת `shared/schemas_notebooklm_v2.py` (`<= 95 LOC`) עבור `NotebookSummary`, `NotebookListResponse`, `NotebookActionDraftRequest`, `NotebookActionDraftResponse`.
  - הוספת `TOPIC_MCP_NOTEBOOKLM_ACTION_REQUESTED = "mcp.notebooklm.action.requested"` ל-`shared/events_topics.py`.
  - רישום `notebooklm_workspace_actions` ב-`shared/rbac_matrix.py` (`operator`/`developer`/`admin`; חסום ל-`viewer` בפעולות כתיבה).
- **מחבר NotebookLM v2 (`services/ops_agent_service/`):**
  - יצירת `services/ops_agent_service/notebooklm_v2_connector.py` (`<= 175 LOC`) התומך ב:
    - `list`: שליפת רשימת מחברות (`notebook_id`, `title`, `source_count`) עם `OFFLINE_FALLBACK=true`.
    - `add_source`: ולידציית `https://` בלבד + טיוטת HITL (`hitl_required=True`, `executed=False`).
    - `audio`: בקשת הפקת Audio Overview למחברת נתונה תחת HITL (`hitl_required=True`, `executed=False`).
    - `note`: ניקוי PII + עטיפת `<untrusted_data>` + טיוטת שמירת הערה תחת HITL (`hitl_required=True`, `executed=False`).
- **כלי MCP `#69`, HITL וטלגרם:**
  - יצירת `services/mcp_server_service/tools_notebooklm_v2.py` (`<= 125 LOC`) ו-`services/mcp_server_service/tools_registry_phase29.py` (`<= 75 LOC`), וחיבור ל-`tools_registry.py` (`68 -> 69` כלי MCP).
  - הוספת 3 מדיניות HITL ב-`services/hitl_service/policies.yaml` (`notebooklm_add_source`, `notebooklm_generate_audio`, `notebooklm_save_note` — כולן עם `allow_auto_approve: false`).
  - יצירת `services/notification_service/services/notebooklm_v2_commands.py` (`<= 125 LOC`) עבור `/nb list`, `/nb add <url>`, `/nb audio <notebook_id>`, `/nb note <text>` וחיווט ב-`command_router.py`.

## Capabilities
### New Capabilities
- `notebooklm-v2-workspace-actions`: רשימת מחברות Read-Only (`/nb list`), והוספת מקורות (`/nb add`), הפקת Audio Overview (`/nb audio`) ושמירת הערות (`/nb note`) בשער HITL קשיח דרך MCP `#69` (`notebooklm_workspace_actions`).

## Non-Goals / Out of Scope
- **אין לגעת ב-`app/`** (המונולית המורשת קפואה לחלוטין).
- אין מחיקת מחברות או מקורות קיימים ב-NotebookLM.
- אין ביצוע אוטומטי של `add_source`, `audio` או `note` ללא אישור HITL מפורש מהמשתמש.

## Impact
- **שירותים מושפעים:** `shared/`, `services/ops_agent_service/`, `services/mcp_server_service/`, `services/hitl_service/`, `services/notification_service/`.
- **בדיקות והערכות:** `tests/test_notebooklm_v2_actions.py` (`<= 185 LOC`) + תרחישי Eval דטרמיניסטיים ב-`evals/`.
