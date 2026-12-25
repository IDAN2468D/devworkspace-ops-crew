# Design — `vehicle-ev-maintenance-ops` (Phase 35D)

## ארכיטקטורה וזרימת נתונים
```text
[Telegram: /car status | log | insurance | cost]
        │
        ▼
[car_commands.py] ──► [MCP #81: vehicle_ev_ops] ──► [israel_lifeops_service/vehicle_ev_ops.py]
                                   │                       ├── SQLite Vehicle & Energy Ledger (tenant_id)
                                   │                       ├── 30/14/7d Renewal Countdown + Cost/km (₪)
                                   │                       └── Insurance Hike >10% + <untrusted_data>
                                   └── (propose_insurance_draft) ──► [HITL: car_insurance_quote_draft (MEDIUM)]
```

## מיפוי קבצים ותקרת `<= 200 LOC`
| קובץ | פעולה | תקרת שורות צפויה | אחריות |
| :--- | :--- | :--- | :--- |
| `shared/schemas_phase35_vehicle.py` | חדש | `~125 LOC` | סכמות `VehicleProfile`, `EnergyCostEntry`, `InsuranceCompareResult`, `VehicleStatusReport` |
| `services/israel_lifeops_service/vehicle_ev_ops.py` | חדש | `~185 LOC` | מעקב תחזוקה וטעינה/דלק ב-SQLite פר-Tenant והשוואת ביטוח |
| `services/ops_agent_service/agents_vehicle_ops.py` | חדש | `~115 LOC` | סוכן `#42` (`VehicleOpsAgent`) וחיווט ב-`domain_router.py` |
| `services/mcp_server_service/tools_vehicle_ops.py` | חדש | `~140 LOC` | כלי MCP `#81` (`status`, `log_cost`, `compare_insurance`, `propose_insurance_draft`) |
| `services/hitl_service/policies.yaml` + `handlers_phase35.py` | עדכון | `<= 190 LOC` | מדיניות ו-handler ל-`car_insurance_quote_draft` (`MEDIUM`, `allow_auto_approve: false`) |
| `services/notification_service/services/car_commands.py` | חדש | `~155 LOC` | פקודת `/car` בעברית RTL עם `try/except` מלא |
| `tests/test_phase35_vehicle_ops.py` | חדש | `~185 LOC` | בדיקות עלות לק"מ, התראות חידוש, ביטוח `>10%`, HITL, MCP `#81` ו-`/car` |
