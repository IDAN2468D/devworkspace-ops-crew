# Proposal — `contract-legal-redline-agent` (Phase 34A)

## Why
לפרויקט `devworkspace-ops-crew` קיים כבר `document_ingestion_service` (`:8011`) לחילוץ OCR מקבלות ומסמכים, אך אין סוכן ייעודי המנתח **חוזים, הסכמי שכירות, חוזי עבודה, פוליסות ביטוח ותנאי מנוי** כדי לאתר סעיפים מסוכנים (חידוש אוטומטי, קנסות יציאה, אי-תחרות גורפת, הגבלת אחריות חד-צדדית, העלאת שכר דירה לא מוגבלת), להציע ניסוחים חלופיים בעברית/אנגלית, ולקבוע תזכורת לפני תאריך הביטול או החידוש.

מטרת השינוי (**Phase 34A — סוכן `#38` `ContractRedlineAgent` + כלי MCP `#76` `contract_redline_audit` + פקודת `/contract` בטלגרם**) היא לספק סקירת חוזים מהירה ומאובטחת (Read-Only + HITL לתזכורות/טיוטות תגובה) ישירות מטקסט, PDF או צילום חוזה בטלגרם, עם הבהרה קבועה שאין מדובר בייעוץ משפטי מוסמך.

## What Changes
- **סכמות משותפות, Kafka ו-RBAC (`shared/`):**
  - יצירת `shared/schemas_phase34_contract.py` (`<= 125 LOC`) עבור `ContractClauseFinding`, `ContractAuditRequest`, `ContractAuditReport` ו-`ContractRenewalReminderRequest`.
  - הוספת נושא Kafka `TOPIC_CONTRACT_AUDIT_COMPLETED = "contract.audit.completed"` ל-`shared/events_topics.py`.
  - רישום כלי MCP `#76` (`contract_redline_audit`) ב-`shared/rbac_matrix.py` (`viewer` לניתוח Read-Only; `developer`/`admin` להצעת תזכורת חידוש או טיוטת תגובה).
- **מנוע סקירת חוזים וסוכן `#38` (`services/ops_agent_service/`):**
  - יצירת `services/ops_agent_service/contract_analyzer.py` (`<= 185 LOC`): ניתוח דטרמיניסטי דו-לשוני (עברית/אנגלית) לזיהוי סעיפי סיכון (`auto_renewal`, `exit_penalty`, `non_compete`, `unilateral_change`, `unlimited_liability`, `deposit_trap`), חישוב ציון סיכון (`0–100`), הצעת ניסוח חלופי, זיהוי תאריכי חידוש/ביטול, עטיפת `<untrusted_data source="contract_doc">`, והצהרת אי-ייעוץ משפטי קבועה.
  - יצירת `services/ops_agent_service/agents_contract.py` (`<= 120 LOC`, סוכן `#38` `ContractRedlineAgent`) וחיווט ב-`domain_router.py`.
- **כלי MCP `#76`, מדיניות HITL ופקודת `/contract` בטלגרם:**
  - יצירת `services/mcp_server_service/tools_contract.py` (`<= 140 LOC`) ו-`tools_registry_phase34.py` (`<= 100 LOC`), וצירוף ל-`tools_registry.py` (`75 -> 76`).
  - הוספת מדיניות `contract_counter_draft` ב-`services/hitl_service/policies.yaml` (`risk_level: HIGH`, `allow_auto_approve: false`, `ttl_seconds: 900`).
  - יצירת `services/notification_service/services/contract_commands.py` (`<= 160 LOC`) עבור `/contract <טקסט>` וניתוח חוזים מ-PDF/תמונה דרך `document_ingestion_service`, עם `try/except` מלא וחיווט ב-`command_router.py` + עדכון `Dockerfiles`.

## Capabilities
### New Capabilities
- `contract-legal-redline-agent`: ניתוח חוזים ומסמכים משפטיים בעברית ובאנגלית (שכירות, עבודה, ביטוח, SaaS), זיהוי סעיפים מסוכנים וציון סיכון `0–100`, ניסוחים חלופיים, חילוץ מועדי חידוש, כלי MCP `#76`, סוכן `#38` ופקודת `/contract` בטלגרם.

## Non-Goals / Out of Scope
- **אין לגעת ב-`app/`** (המונולית המורשת קפואה לחלוטין).
- הסוכן **אינו** מספק ייעוץ משפטי מחייב ואינו מחליף עורך דין — כל דוח חייב לכלול הבהרה מפורשת.
- **אין שליחת מייל או חתימה אוטומטית:** כל טיוטת תגובה לצד השני (`contract_counter_draft`) מחייבת אישור HITL (`allow_auto_approve: false`).
- אין לשמור טקסט חוזה גולמי בלוגים או לחשוף PII בין לקוחות (`tenant_id` isolation).

## Impact
- **שירותים מושפעים:** `shared/`, `services/ops_agent_service/`, `services/mcp_server_service/`, `services/hitl_service/`, `services/notification_service/`.
- **בדיקות והערכות:** `tests/test_phase34_contract_redline.py` (`<= 195 LOC`) + תרחישי Eval דטרמיניסטיים ב-`evals/datasets/`.
