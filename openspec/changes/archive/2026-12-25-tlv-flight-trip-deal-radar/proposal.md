# Proposal — `tlv-flight-trip-deal-radar` (Phase 35B)

## Why
חיפוש טיסות וחופשות מנתב"ג (TLV) דורש השוואת מחיר אמיתי כולל כבודה והמרת מט"ח, ומעקב מתמשך אחר ירידות מחיר. הוספת סוכן `#41` (`TravelDealOpsAgent`) מרחיבה את תבנית `israel-deals-hunter` לעולם הטיסות והחופשות באופן Read-Only לחלוטין (`auto_booking: false`).

## What Changes
- הוספת `shared/schemas_phase35_travel.py`, נושא Kafka `TOPIC_TRAVEL_TLV_PRICE_DROP = "travel.tlv.price_drop"`, ורישום RBAC עבור `tlv_travel_deal_radar`.
- הקמת מנוע `services/israel_lifeops_service/travel_tlv_radar.py` וסוכן `#41` (`TravelDealOpsAgent`) ב-`agents_travel_tlv.py` למעקב מסלולי TLV ב-SQLite פר-Tenant, חישוב עלות דלת-לדלת (טיסה + כבודה + שער מט"ח) והכנת רשימת אריזה/תדריך יומי.
- הוספת כלי MCP `#79` (`tlv_travel_deal_radar`, `78 -> 79`) ב-`tools_travel_tlv.py` ו-`tools_registry_phase35.py`.
- הוספת פקודת טלגרם `/trip watch|search|pack|list` ב-`services/notification_service/services/trip_commands.py` ו-job תקופתי ב-`scheduler_service`.

## Impact & Guardrails
- תקרת `<= 200 LOC` לכל מודול Python, אפס עריכות ב-`app/`.
- Read-Only מוחלט: `read_only=True`, `auto_booking=False`, ואימות `https://` Allowlist בלבד לקישורי הזמנה חיצוניים.
- עטיפת נתוני טיסות חיצוניים ב-`<untrusted_data source="tlv_travel">`.
