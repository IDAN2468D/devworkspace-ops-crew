# Design — `subscription-vampire-hunter` (Phase 35A)

## ארכיטקטורה וזרימת נתונים
```text
[Telegram: /subs scan | list | burn | cancel]
        │
        ▼
[subs_commands.py] ──► [MCP #78: subscription_vampire_audit] ──► [subscription_hunter.py]
                                      │                                  ├── <untrusted_data> + PAN Masking
                                      │                                  ├── Hike >10% & Duplicate Detector
                                      │                                  └── SQLite Ledger (tenant_id)
                                      └── (propose_cancel_draft) ──► [HITL: subscription_cancel_draft (HIGH)]
```

## מיפוי קבצים ותקרת `<= 200 LOC`
| קובץ | פעולה | תקרת שורות צפויה | אחריות |
| :--- | :--- | :--- | :--- |
| `shared/schemas_phase35_subs.py` | חדש | `~120 LOC` | סכמות `SubscriptionItem`, `SubscriptionScanReport`, `SubscriptionCancelDraft` |
| `shared/events_topics.py` | עדכון | `<= 195 LOC` | הוספת `TOPIC_SUBS_VAMPIRE_DETECTED = "subs.vampire.detected"` |
| `shared/rbac_matrix.py` | עדכון | `<= 200 LOC` | רישום `subscription_vampire_audit` |
| `services/ops_agent_service/subscription_hunter.py` | חדש | `~185 LOC` | זיהוי חיובים חוזרים, התייקרויות `>10%`, שריפה שנתית ב-₪ ו-SQLite פר-Tenant |
| `services/ops_agent_service/agents_subscriptions.py` | חדש | `~115 LOC` | סוכן `#40` (`SubscriptionVampireAgent`) וחיווט ב-`domain_router.py` |
| `services/mcp_server_service/tools_subscriptions.py` | חדש | `~140 LOC` | כלי MCP `#78` (`scan`, `list`, `burn_summary`, `propose_cancel_draft`) |
| `services/mcp_server_service/tools_registry_phase35.py` | חדש | `~120 LOC` | רישום כלי Phase 35 (`#78–#82`) וחיבור ב-`tools_registry.py` |
| `services/hitl_service/policies.yaml` + `handlers_phase35.py` | עדכון/חדש | `<= 160 LOC` | מדיניות ו-handler ל-`subscription_cancel_draft` (`HIGH`, `allow_auto_approve: false`) |
| `services/notification_service/services/subs_commands.py` | חדש | `~155 LOC` | פקודת `/subs` בעברית RTL עם `try/except` מלא |
| `tests/test_phase35_subscriptions.py` | חדש | `~185 LOC` | בדיקות זיהוי התייקרויות, בידוד Tenant, HITL, MCP `#78` ו-`/subs` |
