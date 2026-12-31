# Design — `agent-loop-and-dow-guard` (Phase 30B)

## ארכיטקטורה וזרימת נתונים
```text
[Agent Step / Tool Call / A2A Handoff]
        │
        ▼
[ops_agent_service/loop_guard.py]
  ├─► SHA-256 Tool Fingerprint (>= 3 repeats -> QUARANTINE)
  ├─► Agent Handoff History (A->B->A->B or > max_turns -> QUARANTINE)
  ├─► Per-Run USD Cap (interactive $0.50 / cron $0.25 -> QUARANTINE)
  └─► Cache-Busting Detector (cache_hit_ratio < 0.20 x 4 -> WARN)
        │
        ├─► Prometheus: agent_loop_breaks_total, agent_dow_quarantines_total
        ├─► Kafka: agent.loop.quarantined / agent.dow.alert ──► Telegram Alert
        └─► HITL Gate: agent_quarantine_release (HIGH, allow_auto_approve: false)
```

## מיפוי קבצים ותקרת `<= 200 LOC`
| קובץ | פעולה | תקרת שורות צפויה | אחריות |
| :--- | :--- | :--- | :--- |
| `shared/schemas_phase30_loop_guard.py` | חדש | `~95 LOC` | סכמות Pydantic: `LoopGuardStepInput`, `LoopGuardDecision`, `SessionQuarantineState`, `BurnReportSummary` |
| `shared/events_topics.py` | עדכון | `<= 165 LOC` | הוספת `TOPIC_AGENT_LOOP_QUARANTINED` ו-`TOPIC_AGENT_DOW_ALERT` |
| `shared/rbac_matrix.py` | עדכון | `<= 200 LOC` | רישום `agent_loop_dow_guard` לפי תפקידים |
| `services/ops_agent_service/loop_guard.py` | חדש | `~190 LOC` | מחלקת `AgentLoopGuard` עם חתימת `SHA-256`, זיהוי Ping-Pong, תקרת USD, Cache-Busting ו-`InMemoryMetricsRegistry` |
| `services/ops_agent_service/config.py` | עדכון | `<= 150 LOC` | הוספת `loop_guard_max_turns`, `loop_guard_max_identical_calls`, `loop_guard_max_run_usd`, `loop_guard_cron_max_usd` |
| `services/mcp_server_service/tools_loop_guard.py` | חדש | `~140 LOC` | מימוש MCP Tool `#71` (`inspect_session`, `weekly_burn_report`, `propose_quarantine_release`) |
| `services/mcp_server_service/tools_registry_phase30.py` | עדכון | `~90 LOC` | רישום `#71` לצד `#70` (`70 -> 71` כלי MCP) |
| `services/hitl_service/policies.yaml` | עדכון | YAML | הוספת `agent_quarantine_release` (`HIGH`, `allow_auto_approve: false`, `ttl_seconds: 900`) |
| `services/notification_service/` | עדכון | `<= 200 LOC` | פורמט התראת טלגרם לאירוע `agent.loop.quarantined` |
| `tests/test_phase30_loop_dow_guard.py` | חדש | `~190 LOC` | בדיקות יחידה לכל תרחישי הלולאה, Ping-Pong, USD Cap, Cache-Busting, RBAC ו-HITL |

## אבטחה, Guardrails ו-Observability
- **הפרדת אחריות מול `budget_enforcer.py`:** `budget_enforcer.py` ממשיך לנהל מכסת טוקנים יומית ו-Downgrade ל-`flash-lite`; `loop_guard.py` מנהל חסימת לולאות, Ping-Pong, עלות USD פר-ריצה ו-Cache-Busting.
- **Anti-Bypass:** אין פעולת `disable_guard` או `force_release` בכלי ה-MCP; שחרור בידוד עובר תמיד דרך `agent_quarantine_release` תחת HITL (`allow_auto_approve: false`).
- **Tenant Isolation:** כל מצב Quarantine ודוח Burn מבודדים לפי `tenant_id`.
- **אפס שינויים ב-`app/`:** המונולית המורשת לא נערכת כלל.
