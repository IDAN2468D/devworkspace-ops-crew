# Proposal — `vehicle-ev-maintenance-ops` (Phase 35D)

## Why
בעלות על רכב או רכב חשמלי (EV) בישראל דורשת מעקב אחר תאריכי טסט שנתי, חידוש ביטוח חובה ומקיף, טיפולים תקופתיים, ועלות טעינה/דלק לקילומטר. הוספת סוכן `#42` (`VehicleOpsAgent`) בתוך `israel_lifeops_service` מרכזת את כל תחזוקת הרכב ומתריעה מראש על חידושים וקפיצות מחיר בביטוח.

## What Changes
- הוספת `shared/schemas_phase35_vehicle.py`, נושא Kafka `TOPIC_VEHICLE_RENEWAL_ALERT = "vehicle.renewal.alert"`, ורישום RBAC עבור `vehicle_ev_ops`.
- הקמת מנוע `services/israel_lifeops_service/vehicle_ev_ops.py` וסוכן `#42` (`VehicleOpsAgent`) ב-`agents_vehicle_ops.py` למעקב רכבים מבודד `tenant_id` ב-SQLite (`CREATE TABLE IF NOT EXISTS`), חישוב עלות לק"מ (EV kWh או דלק), התראות 30/14/7 יום לטסט/ביטוח, והשוואת הצעת חידוש ביטוח מול שנה שעברה (`>10%` קפיצה).
- הוספת כלי MCP `#81` (`vehicle_ev_ops`, `80 -> 81`) ב-`tools_vehicle_ops.py` ו-`tools_registry_phase35.py`.
- הוספת מדיניות ו-handler `car_insurance_quote_draft` (`MEDIUM`, `allow_auto_approve: false`, `ttl_seconds: 900`) ב-`hitl_service`.
- הוספת פקודת טלגרם `/car status|log|insurance|cost` ב-`services/notification_service/services/car_commands.py`.

## Impact & Guardrails
- תקרת `<= 200 LOC` לכל מודול Python, אפס עריכות ב-`app/`.
- מיסוך מספרי ת"ז/רישוי מלאים בלוגים ואירועי Kafka, ובידוד `<untrusted_data source="insurance_quote">`.
- אפס פנייה אוטומטית לחברות ביטוח ללא אישור HITL (`allow_auto_approve: false`).
