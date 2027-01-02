# oref-alerts-v4b-family-continuity-federation Specification

## Purpose

משלים את חבילת פיקוד העורף (`oref-alerts-v4b-family-continuity-federation`, Phase 48B) באמצעות כלי `MCP` `#95` (`oref_family_comm_ops`), כלי `MCP` `#96` (`oref_continuity_ops`), פדרציה מאובטחת של 3 שרתי `MCP` חיצוניים דרך `mcp_meta_broker` (`#87`), הרחבת סוכן `#52` ופקודות טלגרם `/oref family | continuity | federate`.

## Requirements

### Requirement: MCP #95 oref_family_comm_ops for family escalation and calm status broadcast
המערכת SHALL לרשום את כלי `MCP` `#95` (`oref_family_comm_ops`) לבדיקת סטטוס הסלמה משפחתית (`escalation_status`, `fallback_plan`) ולהצעות `HITL v2` לשידור הודעת הרגעה (`propose_calm_broadcast`) ולהפעלת הסלמה (`propose_escalation`) עם מיסוך מלא של `PII`.

#### Scenario: Escalation status identifies unresponsive family members without leaking PII
- **GIVEN** סשן צ'ק-אין פעיל שבו משתתף אחד לא הגיב מעל `escalation_minutes=10`
- **WHEN** נקרא `oref_family_comm_ops(action="escalation_status", session_id="chk_123", tenant_id="t1")`
- **THEN** מוחזרת רשימת ממתינים עם מזהים ממוסכים (`****1234`), `escalation_due: true` ו-`recommended_fallback: ["telegram_dm", "email", "voice_pwa"]`.

#### Scenario: Family broadcast and escalation require HITL v2 approval
- **WHEN** משתמש `operator` קורא ל-`propose_calm_broadcast` או `propose_escalation`
- **THEN** מוחזרת הצעת `HITL v2` (`oref_family_broadcast` או `oref_family_escalate`, `risk_level: "MEDIUM"`, `allow_auto_approve: false`, `executed_write: false`) ללא שליחה אוטומטית.

### Requirement: MCP #96 oref_continuity_ops for K8s freeze, SLO tagging, and PC UPS check
המערכת SHALL לרשום את כלי `MCP` `#96` (`oref_continuity_ops`) לבדיקת מוכנות תשתיתית (`continuity_status`, `pc_power_status`) ולהצעות `HITL v2` להקפאת `k3s` (`propose_k8s_freeze`, `HIGH`), תיוג `SLO` (`propose_slo_tag`, `MEDIUM`) וטיוטת מענה אוטומטי (`propose_autoresponder`, `MEDIUM`).

#### Scenario: Active rocket alert triggers K8s deployment freeze proposal via HITL HIGH
- **GIVEN** התראה קריטית פעילה בעיר המשתמש ומשתמש עם תפקיד `operator`
- **WHEN** נקרא `oref_continuity_ops(action="propose_k8s_freeze", namespace="devworkspace", deployment="ops-agent-service", caller_role="operator")`
- **THEN** מוחזרת הצעת `HITL v2` (`oref_continuity_freeze_k8s`, `risk_level: "HIGH"`, `allow_auto_approve: false`, `executed_write: false`) המכבדת את חסימות `k8s-cluster-ops-mcp` (`kube-system` נחסם ב-`403 K8S_RESOURCE_DENIED`).

#### Scenario: SLO emergency tagging and PC power check degrade safely offline
- **WHEN** נקרא `oref_continuity_ops(action="pc_power_status")` כש-`local_pc_bridge` אינו זמין
- **THEN** מוחזר `{"ok": true, "mode": "offline_fallback", "ups_status": "unknown", "recommended_action": "manual_save", "safety_disclaimer": ...}` ללא קריסה.

### Requirement: External Oref MCP federation presets via mcp_meta_broker #87
המערכת SHALL לספק קטלוג תבניות פדרציה מאומתות (`Miklat-MCP`, `pikud-a-oref-mcp`, `Red-Alert-Monitoring-Stack`) המשולב עם `mcp_meta_broker` (`#87`), עם אימות `HTTPS`/SSRF allowlist, רישום דרך `HITL v2` (`CRITICAL`) והגדרת `read_only: true` כברירת מחדל.

#### Scenario: Federation preset lookup and broker registration proposal
- **GIVEN** משתמש `admin` המבקש לרשום את `miklat_mcp`, `pikud_a_oref_mcp` או `red_alert_stack_mcp`
- **WHEN** מתבצעת קריאה להפקת הצעת רישום דרך קטלוג הפדרציה ו-`mcp_meta_broker`
- **THEN** נבדקת כתובת היעד מול `mcp_broker_guard` (חסימת IP פרטי/Metadata ב-`403`), ומוחזרת הצעת `HITL v2` (`mcp_broker_register_server`, `risk_level: "CRITICAL"`, `allow_auto_approve: false`, `read_only: true`).

#### Scenario: Unknown federation preset rejected deterministically
- **WHEN** מתבקש `preset_id` שאינו קיים בקטלוג
- **THEN** מוחזר `404` עם `{"ok": false, "error_code": "OREF_V4_PRESET_NOT_FOUND", "safety_disclaimer": ...}`.

### Requirement: Telegram /oref family, continuity, federate subcommands and Agent #52 extension
המערכת SHALL להרחיב את סוכן `#52` (`OrefEmergencySuiteAgent`) ואת פקודת `/oref` בתתי-פקודות `family`, `continuity` ו-`federate` עם כרטיסי HTML מוגני `XSS`, אימות `chat.id` ומיסוך `PII`.

#### Scenario: Telegram /oref federate lists verified external MCP presets safely
- **WHEN** משתמש שולח `/oref federate` או `/oref continuity`
- **THEN** מוחזר כרטיס HTML מוגן `XSS` המציג את תבניות הפדרציה או סטטוס הרציפות עם כפתורי פעולה מאומתים ו-`safety_disclaimer`.

### Requirement: Phase 48B tool registry integrity, 200-LOC ceiling, and zero legacy app edits
המערכת SHALL לעדכן את `TOOL_REGISTRY` מ-`94` ל-`96` כלים, לאכוף תקרת `200` שורות לכל קובץ Python חדש/מעודכן, להשאיר את `app/` ללא שינוי, ולעבור את כל שערי `pytest`, `ruff`, `evals` ו-`docker compose config -q`.

#### Scenario: Full Phase 48B CI verification gates pass
- **WHEN** מופעלים `scripts/check_line_limits.py`, `ruff check .`, `pytest tests/ -q`, `evals.runner --mode deterministic --strict` ו-`docker compose config -q`
- **THEN** כל הבדיקות עוברות בקוד יציאה `0`, ספירת הכלים היא `96`, `evals/oref_alerts_v4b.py` עובר בציון `1.0`, ו-`git diff --name-only app/` ריק.
