# Design — `tlv-flight-trip-deal-radar` (Phase 35B)

## ארכיטקטורה וזרימת נתונים
```text
[Telegram: /trip search | watch | pack | list]  /  [Scheduler: travel_watch_job.py]
        │
        ▼
[trip_commands.py] ──► [MCP #79: tlv_travel_deal_radar] ──► [travel_tlv_radar.py]
                                                                 ├── <untrusted_data source="tlv_travel">
                                                                 ├── Door-to-Door ILS (Fare + Baggage + FX)
                                                                 ├── SQLite Watchlist (tenant_id)
                                                                 └── Read-Only (auto_booking=False)
```

## מיפוי קבצים ותקרת `<= 200 LOC`
| קובץ | פעולה | תקרת שורות צפויה | אחריות |
| :--- | :--- | :--- | :--- |
| `shared/schemas_phase35_travel.py` | חדש | `~120 LOC` | סכמות `TravelDealOffer`, `TravelWatchRecord`, `PackingChecklistResponse` |
| `shared/events_topics.py` | עדכון | `<= 198 LOC` | הוספת `TOPIC_TRAVEL_TLV_PRICE_DROP = "travel.tlv.price_drop"` |
| `services/israel_lifeops_service/travel_tlv_radar.py` | חדש | `~185 LOC` | חישוב עלות כוללת, Watchlist מבודד `tenant_id`, ורשימת אריזה |
| `services/ops_agent_service/agents_travel_tlv.py` | חדש | `~115 LOC` | סוכן `#41` (`TravelDealOpsAgent`) וחיווט ב-`domain_router.py` |
| `services/mcp_server_service/tools_travel_tlv.py` | חדש | `~140 LOC` | כלי MCP `#79` (`search`, `watch`, `list_watches`, `packing_list`) |
| `services/notification_service/services/trip_commands.py` | חדש | `~155 LOC` | פקודת `/trip` בעברית RTL עם `try/except` מלא |
| `tests/test_phase35_travel_radar.py` | חדש | `~180 LOC` | בדיקות עלות דלת-לדלת, Watchlist, Read-Only, MCP `#79` ו-`/trip` |
