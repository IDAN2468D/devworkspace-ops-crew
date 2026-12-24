# Proposal — `notebooklm-deep-research-bridge`

## Why
ב-`devworkspace-ops-crew` קיים `rag_service` מקומי (ChromaDB) למסמכי פרויקט, אך חלק ניכר ממחקר עומק, מחברות קורסים ומסמכי ארכיטקטורה מנוהל במחברות **NotebookLM**.
מטרת השינוי היא לחבר את **NotebookLM MCP** כמחבר Read-Only מאובטח (`notebooklm_research_query`, **MCP #66**), כולל פקודת `/nb ask <query>` בטלגרם, עטיפת `<untrusted_data>`, מיסוך PII, ו-`OFFLINE_FALLBACK` דטרמיניסטי לבדיקות CI/מקומיות.

## What Changes
- **סכמות משותפות, Kafka ו-RBAC (`shared/`):**
  - יצירת/עדכון `shared/schemas_phase28.py` (`<= 120 LOC`) עם `NotebookLMQueryRequest`, `NotebookLMQueryResponse`, `NotebookLMCitation`.
  - הוספת `TOPIC_MCP_NOTEBOOKLM_QUERIED = "mcp.notebooklm.queried"` ל-`shared/events_topics.py`.
  - רישום `notebooklm_research_query` ב-`shared/rbac_matrix.py` (`viewer`/`operator`/`developer`/`admin`, Read-Only).
- **מחבר MCP חיצוני (`services/ops_agent_service/`):**
  - יצירת `services/ops_agent_service/mcp_connectors_phase28.py` (`<= 180 LOC`) עם מחבר Read-Only ל-`MCP_NOTEBOOKLM_URL`, ולידציית `MCP Security Firewall`, עטיפת `<untrusted_data>`, ו-`OFFLINE_FALLBACK=true`.
- **כלי MCP #66 + טלגרם (`services/mcp_server_service/`, `services/notification_service/`):**
  - יצירת `services/mcp_server_service/tools_notebooklm.py` (`<= 110 LOC`) ורישום ב-`services/mcp_server_service/tools_registry_phase28.py` (`<= 95 LOC`).
  - הוספת פקודת `/nb ask <query>` ב-`services/notification_service/services/phase28_commands.py` (`<= 140 LOC`).

## Capabilities
### New Capabilities
- `notebooklm-deep-research-bridge`: שאילתות Read-Only למחברות NotebookLM דרך MCP #66 (`notebooklm_research_query`), תשובות מבוססות-ציטוטים, פקודת `/nb ask`, ואירוע Kafka `mcp.notebooklm.queried`.

## Non-Goals / Out of Scope
- **אין לגעת ב-`app/`** (המונולית המורשת קפואה לחלוטין).
- אין יצירה, מחיקה או שינוי מקורות בתוך NotebookLM — גישת Read-Only בלבד.
- אין שמירת תוכן מסמכים גולמי או PII באירועי Kafka.

## Impact
- **שירותים מושפעים:** `shared/`, `services/ops_agent_service/`, `services/mcp_server_service/`, `services/notification_service/`.
- **בדיקות:** `tests/test_phase28_external_mcp_trio.py` (`<= 195 LOC`) + תרחישי Eval דטרמיניסטיים ב-`evals/`.
