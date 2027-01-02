# Design — Phase 48A (`oref-alerts-v4a-policy-readiness-intel`)

## 1. Architecture Overview

Phase 48A מקים את התשתית המודולרית של חבילת כלי פיקוד העורף החדשה ללא מיקרוסרוויס נוסף:
1. **3 כלי MCP חדשים (`#92`–`#94`)** הנרשמים דרך `services/mcp_server_service/tools_registry_phase48a.py` (`TOOL_REGISTRY`: `91 -> 94`).
2. **SQLite מבודד-`tenant`** (`oref_readiness.db` עם fallback ל-`:memory:` בבדיקות) עבור מלאי תיק החירום ודיווחי מצב מקלטים.
3. **מנוע מודיעין Read-Only** (`oref_intel_engine.py`) מעל `services/oref_alerts_service/storage_ro.py` (`SELECT` + `LIMIT <= 500` + `timeout = 5s`).
4. **סוכן `#52` (`OrefEmergencySuiteAgent`)** עם דומיין `oref_emergency_suite` ופקודות טלגרם `/oref policy | kit | intel`.

## 2. File-by-File Module Map (Strict `<= 200 LOC`)

| קובץ | תפקיד | תקרת שורות צפויה |
|---|---|---|
| `shared/schemas_phase48a_oref.py` | סכמות Pydantic + קודי שגיאה `OREF_V4_*` עבור `#92`, `#93`, `#94` | `<= 175 LOC` |
| `shared/rbac_phase48a_oref.py` | הגדרות RBAC לכלים `#92`–`#94` וחיווט ל-`shared/rbac_matrix.py` | `<= 45 LOC` |
| `shared/oref_policy_data.py` | נתוני `offline_fallback` למדיניות התגוננות ואזורי הנחיות | `<= 140 LOC` |
| `services/mcp_server_service/oref_readiness_store.py` | SQLite מבודד-`tenant` למלאי ממ"ד, תפוגות `30/14/3` ודיווחי מקלטים | `<= 175 LOC` |
| `services/mcp_server_service/oref_intel_engine.py` | זיהוי `barrage_clusters`, משך עד `all_clear` ו-`safe_windows` | `<= 170 LOC` |
| `services/mcp_server_service/tools_oref_policy.py` | **MCP `#92` `oref_defense_policy_ops`** | `<= 165 LOC` |
| `services/mcp_server_service/tools_oref_readiness.py` | **MCP `#93` `oref_shelter_readiness_ops`** | `<= 175 LOC` |
| `services/mcp_server_service/tools_oref_intel.py` | **MCP `#94` `oref_incident_intelligence_ops`** (Read-Only) | `<= 150 LOC` |
| `services/mcp_server_service/tools_registry_phase48a.py` | רישום `#92`–`#94` + `PHASE48A_STRICT_TENANT_TOOLS` | `<= 95 LOC` |
| `services/hitl_service/handlers_phase48a_oref.py` | מטפלי `HITL v2` (`oref_policy_meeting_shift`, `oref_kit_mutate`, `oref_shelter_report`) | `<= 145 LOC` |
| `services/ops_agent_service/agents_oref_suite.py` | **Agent `#52` `OrefEmergencySuiteAgent`** (דומיין `oref_emergency_suite`) | `<= 140 LOC` |
| `services/notification_service/services/oref_v4a_commands.py` | תתי-פקודות `/oref policy | kit | intel` עם HTML מוגן `XSS` | `<= 170 LOC` |
| `evals/oref_alerts_v4a.py` | 4 תרחישי Eval דטרמיניסטיים (RBAC, Tenant Isolation, HITL, Read-Only Guard) | `<= 150 LOC` |
| `tests/test_phase48a_oref_mcp_suite.py` | בדיקות יחידה מלאות ל-`#92`, `#93`, `#94`, סוכן `#52`, HITL וטלגרם | `<= 200 LOC` |

## 3. HITL v2 Policies & Error Codes

| Action Type | MCP Tool | Risk Level | TTL | Min Role |
|---|---|---|---|---|
| `oref_policy_meeting_shift` | `#92` | `MEDIUM` | `900s` | `operator` |
| `oref_kit_mutate` | `#93` | `MEDIUM` | `900s` | `operator` |
| `oref_shelter_report` | `#93` | `MEDIUM` | `900s` | `operator` |

- **קודי שגיאה:** `OREF_V4_INVALID_INPUT=400`, `OREF_V4_WINDOW_EXCEEDED=400`, `OREF_V4_TENANT_REQUIRED=400`, `FORBIDDEN=403`, `OREF_V4_UPSTREAM_UNAVAILABLE=503`.
- **אבטחה:** עיטוף `<untrusted_data source="oref_v4a">`, `safety_disclaimer` בכל תגובה, ומיסוך `PII`.
