# Design — `notebooklm-deep-research-bridge`

## 1. ארכיטקטורה וזרימת נתונים
```text
Telegram `/nb ask <query>` / MCP #66 (`notebooklm_research_query`)
  -> `services/mcp_server_service/tools_notebooklm.py`
  -> `services/ops_agent_service/mcp_connectors_phase28.py` (Read-Only + Offline Fallback)
       1) Query length & input guard check (<= 500 chars)
       2) External NotebookLM MCP call (or deterministic mock when OFFLINE_FALLBACK=true)
       3) Wrap external excerpts in `<untrusted_data>` + strip PII
  -> Publish `TOPIC_MCP_NOTEBOOKLM_QUERIED` (PII-stripped)
```

## 2. מיפוי קבצים ותקרת 200 שורות
| קובץ | פעולה | אחריות יחידה | תקרת שורות |
|---|---|---|---|
| `shared/schemas_phase28.py` | `Create` | מודלי Pydantic v2 של Phase 28 | `<= 120` |
| `shared/events_topics.py` | `Modify` | הוספת `TOPIC_MCP_NOTEBOOKLM_QUERIED` | `<= 175` |
| `shared/rbac_matrix.py` | `Modify` | רישום הרשאות `notebooklm_research_query` | `<= 200` |
| `services/ops_agent_service/mcp_connectors_phase28.py` | `Create` | מחברי Read-Only של Phase 28 | `<= 180` |
| `services/mcp_server_service/tools_notebooklm.py` | `Create` | כלי MCP #66 `notebooklm_research_query` | `<= 110` |
| `services/mcp_server_service/tools_registry_phase28.py` | `Create` | רישום כלי Phase 28 (`#66`–`#68`) | `<= 95` |
| `services/notification_service/services/phase28_commands.py` | `Create` | פקודות `/nb`, `/scout`, `/cal` | `<= 140` |

## 3. אבטחה (Zero-Trust)
- **Read-Only Only:** אפס פעולות כתיבה/מחיקה במחברות.
- **Indirect Prompt Injection Defense:** כל קטע שמגיע ממחברת נעטף ב-`<untrusted_data>`.
- **Zero Secrets:** `MCP_NOTEBOOKLM_URL` ו-Token מוגדרים דרך משתני סביבה בלבד (`infra/k8s/base/secret.example.yaml` עם placeholders).
