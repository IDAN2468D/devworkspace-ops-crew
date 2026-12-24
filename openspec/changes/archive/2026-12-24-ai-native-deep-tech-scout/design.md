# Design — `ai-native-deep-tech-scout`

## 1. ארכיטקטורה וזרימת נתונים
```text
Telegram `/scout <topic>` / MCP #67 (`exa_deep_tech_scout`)
  -> `services/mcp_server_service/tools_exa_scout.py`
  -> `services/ops_agent_service/mcp_connectors_phase28.py` (Exa Read-Only Connector)
       1) Validate query & `1 <= max_results <= 10`
       2) Call `MCP_EXA_URL` (or deterministic mock when `OFFLINE_FALLBACK=true`)
       3) Wrap snippets in `<untrusted_data>` & sanitize URLs (`https://` only)
  -> Publish `TOPIC_MCP_EXA_SCOUTED` (`mcp.exa.scouted`)
```

## 2. מיפוי קבצים ותקרת 200 שורות
| קובץ | פעולה | אחריות יחידה | תקרת שורות |
|---|---|---|---|
| `shared/schemas_phase28.py` | `Modify` | מודלי `ExaScoutRequest` / `ExaScoutResponse` | `<= 120` |
| `shared/events_topics.py` | `Modify` | הוספת `TOPIC_MCP_EXA_SCOUTED` | `<= 175` |
| `shared/rbac_matrix.py` | `Modify` | רישום הרשאות `exa_deep_tech_scout` | `<= 200` |
| `services/ops_agent_service/mcp_connectors_phase28.py` | `Modify` | מחבר Read-Only ל-Exa MCP | `<= 180` |
| `services/mcp_server_service/tools_exa_scout.py` | `Create` | כלי MCP #67 `exa_deep_tech_scout` | `<= 110` |
| `services/mcp_server_service/tools_registry_phase28.py` | `Modify` | רישום `exa_deep_tech_scout` | `<= 95` |
| `services/notification_service/services/phase28_commands.py` | `Modify` | פקודת `/scout <topic>` | `<= 140` |

## 3. אבטחה (Zero-Trust)
- **URL Allowlist Scheme:** החזרת קישורי `https://` בלבד (חסימת `javascript:` / `file:` / `data:`).
- **Prompt Injection Defense:** כל תקציר חיצוני מ-Exa נעטף ב-`<untrusted_data>`.
- **Zero Secrets in Git:** `EXA_API_KEY` מוגדר כ-placeholder בלבד ב-`.env.example` ו-`infra/k8s/base/secret.example.yaml`.
