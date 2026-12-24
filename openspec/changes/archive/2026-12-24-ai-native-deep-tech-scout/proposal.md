# Proposal — `ai-native-deep-tech-scout`

## Why
חיפוש אינטרנט רגיל מחזיר רעש SEO ודפי שיווק, בעוד שעבודת פיתוח ומחקר טכני דורשת חיפוש סמנטי ממוקד בדוקומנטציה, ריפוזיטוריז ומאמרים הנדסיים.
מטרת השינוי היא לשלב את **Exa AI Search MCP** (`exa_deep_tech_scout`, **MCP #67**) כמחבר Read-Only ב-`ops_agent_service` / `search_service`, עם פקודת `/scout <topic>` בטלגרם, ציטוטים מאומתים ו-`OFFLINE_FALLBACK` לבדיקות.

## What Changes
- **סכמות משותפות, Kafka ו-RBAC (`shared/`):**
  - הוספת `ExaScoutRequest`, `ExaScoutHit`, `ExaScoutResponse` ב-`shared/schemas_phase28.py` (`<= 120 LOC`).
  - הוספת `TOPIC_MCP_EXA_SCOUTED = "mcp.exa.scouted"` ל-`shared/events_topics.py`.
  - רישום `exa_deep_tech_scout` ב-`shared/rbac_matrix.py` (`viewer`/`operator`/`developer`/`admin`).
- **מחבר Exa MCP + כלי MCP #67 + טלגרם:**
  - הוספת מחבר Read-Only ל-`MCP_EXA_URL` ב-`services/ops_agent_service/mcp_connectors_phase28.py` (`<= 180 LOC`) עם הגבלת `max_results` (`1..10`) ועטיפת `<untrusted_data>`.
  - יצירת `services/mcp_server_service/tools_exa_scout.py` (`<= 110 LOC`) ורישום כלי MCP `#67` ב-`tools_registry_phase28.py`.
  - חיווט פקודת `/scout <topic>` ב-`services/notification_service/services/phase28_commands.py`.

## Capabilities
### New Capabilities
- `ai-native-deep-tech-scout`: חיפוש סמנטי טכני Read-Only דרך Exa MCP (`exa_deep_tech_scout`, MCP #67) עם ציטוטי URL מאומתים, סינון דומיינים, פקודת `/scout` ואירוע `mcp.exa.scouted`.

## Non-Goals / Out of Scope
- **אין לגעת ב-`app/`** (המונולית המורשת קפואה לחלוטין).
- אין גרידת אתרים מוגני סיסמה או ביצוע בקשות כתיבה חיצוניות.
- אין שמירת מפתח `EXA_API_KEY` ב-Git (רק placeholder ב-`.env.example` וב-`secret.example.yaml`).

## Impact
- **שירותים מושפעים:** `shared/`, `services/ops_agent_service/`, `services/mcp_server_service/`, `services/notification_service/`, `services/search_service/`.
- **בדיקות:** `tests/test_phase28_external_mcp_trio.py` + תרחישי Eval דטרמיניסטיים.
