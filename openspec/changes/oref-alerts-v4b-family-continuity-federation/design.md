# Design — Phase 48B (`oref-alerts-v4b-family-continuity-federation`)

## 1. Architecture Overview

Phase 48B מרחיב את התשתית של Phase 48A בשכבת תגובה מבצעית, רציפות DevOps ופדרציית MCP חיצונית:
1. **2 כלי MCP חדשים (`#95`, `#96`)** הנרשמים דרך `services/mcp_server_service/tools_registry_phase48b.py` (`TOOL_REGISTRY`: `94 -> 96`).
2. **חיבורים צולבים מוגנים:** `#96` פונה באופן מבוקר לחוקי `k8s_cluster_ops` (`#85`), `slo_postmortem_ops` (`#91`) ו-`local_pc_bridge`, עם `offline_fallback` דטרמיניסטי כשאחד היעדים אינו זמין.
3. **פדרציית MCP חיצונית (`#87`):** `shared/oref_federation_presets.py` מספק 3 תבניות מאומתות (`miklat_mcp`, `pikud_a_oref_mcp`, `red_alert_stack_mcp`) הנרשמות אך ורק דרך `mcp_meta_broker` + `mcp_broker_guard` + `HITL CRITICAL`.

## 2. File-by-File Module Map (Strict `<= 200 LOC`)

| קובץ | תפקיד | תקרת שורות צפויה |
|---|---|---|
| `shared/schemas_phase48b_oref.py` | סכמות Pydantic + קודי שגיאה עבור `#95` (Family), `#96` (Continuity) ופדרציה | `<= 165 LOC` |
| `shared/rbac_phase48b_oref.py` | הגדרות RBAC לכלים `#95`–`#96` וחיווט ל-`shared/rbac_matrix.py` | `<= 40 LOC` |
| `shared/oref_federation_presets.py` | תבניות פדרציה מאומתות ל-`Miklat-MCP`, `pikud-a-oref-mcp`, `Red-Alert-Monitoring-Stack` | `<= 110 LOC` |
| `services/mcp_server_service/tools_oref_family.py` | **MCP `#95` `oref_family_comm_ops`** (הסלמה, Fallback, מיסוך `PII`) | `<= 165 LOC` |
| `services/mcp_server_service/tools_oref_continuity.py` | **MCP `#96` `oref_continuity_ops`** (K8s freeze, SLO tag, Auto-Responder, UPS) | `<= 180 LOC` |
| `services/mcp_server_service/tools_registry_phase48b.py` | רישום `#95`–`#96` + `PHASE48B_STRICT_TENANT_TOOLS` | `<= 85 LOC` |
| `services/hitl_service/handlers_phase48b_oref.py` | מטפלי `HITL v2` ל-5 פעולות הכתיבה של Phase 48B + `AuditLedgerSigner` | `<= 165 LOC` |
| `services/notification_service/services/oref_v4b_commands.py` | תתי-פקודות `/oref family | continuity | federate` עם HTML מוגן `XSS` | `<= 175 LOC` |
| `evals/oref_alerts_v4b.py` | 4 תרחישי Eval דטרמיניסטיים (PII Masking, K8s Guard, SSRF Federation, Offline Fallback) | `<= 150 LOC` |
| `tests/test_phase48b_oref_mcp_suite.py` | בדיקות יחידה מלאות ל-`#95`, `#96`, פדרציה, HITL וטלגרם | `<= 200 LOC` |

## 3. HITL v2 Policies & Risk Matrix

| Action Type | MCP Tool | Risk Level | TTL | Min Role |
|---|---|---|---|---|
| `oref_family_broadcast` | `#95` | `MEDIUM` | `600s` | `operator` |
| `oref_family_escalate` | `#95` | `MEDIUM` | `600s` | `operator` |
| `oref_continuity_tag_slo` | `#96` | `MEDIUM` | `900s` | `operator` |
| `oref_continuity_autoresponder` | `#96` | `MEDIUM` | `900s` | `operator` |
| `oref_continuity_freeze_k8s` | `#96` | `HIGH` | `600s` | `operator` |
| `mcp_broker_register_server` *(קיים)* | `#87` | `CRITICAL` | `600s` | `admin` |

## 4. External MCP Federation Presets (`shared/oref_federation_presets.py`)

1. **`miklat_mcp`**: `danielrosehill/Miklat-MCP` + `Miklat-MCP-Data` — מקלטים ציבוריים ב-GeoJSON (נגישות, קיבולת, קומה עמוקה, אזור התרעה).
2. **`pikud_a_oref_mcp`**: `LeonMelamud/pikud-a-oref-mcp` — FastMCP מבוסס SSE Pub-Sub עם Fuzzy Matching עברי כגיבוי (Redundancy).
3. **`red_alert_stack_mcp`**: `danielrosehill/Red-Alert-Monitoring-Stack` — Streamable HTTP MCP עם `get_sample_payloads` ל-Evals וגשר MQTT/HA.
