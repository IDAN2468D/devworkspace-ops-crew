# Design — `pc-computer-use-autopilot` (Phase 36)

## ארכיטקטורה וזרימת נתונים
```text
[Telegram: /autopilot plan <מטרה> | status | abort]
        │
        ▼
[autopilot_commands.py] ──► [MCP #83: pc_computer_use_autopilot] ──► [pc_autopilot_planner.py (#44)]
                                         │                                   ├── <untrusted_data source="pc_screen">
                                         │                                   ├── 1..8 Bounded Steps + Dry-Run Preview
                                         │                                   └── PII Redaction (zero auto-execute)
                                         │
                                         └── (propose_execute, admin) ──► [HITL: pc_autopilot_execute_plan (CRITICAL, 600s)]
                                                                                  │ (רק אחרי Approve ידני בטלגרם)
                                                                                  ▼
                                                                   [Local PC Bridge :8787 (HMAC + Kill Switch)]
                                                                     └── POST /pc/autopilot/run-plan
                                                                           ├── Per-Step Hard Deny-List + Window Allowlist
                                                                           ├── Safe Hotkey Allowlist + Bounds Clamping
                                                                           └── Post-Step Verification Screenshot (<=512KB)
```

## מיפוי קבצים ותקרת `<= 200 LOC`
| קובץ | פעולה | תקרת שורות צפויה | אחריות |
| :--- | :--- | :--- | :--- |
| `shared/schemas_phase36_autopilot.py` | חדש | `~135 LOC` | סכמות `AutopilotStep`, `AutopilotPlan`, `AutopilotRunRequest`, `AutopilotRunResult` |
| `shared/events_topics_phase35.py` / `rbac_phase35.py` | עדכון | `<= 200 LOC` | נושאי `pc.autopilot.{planned,executed}` ורישום RBAC ל-`pc_computer_use_autopilot` |
| `services/local_pc_bridge/autopilot_executors.py` | חדש | `~185 LOC` | ביצוע מדורג (`focus_window`, `click`, `type_text`, `hotkey`, `scroll`, `wait`), Hard Deny לפני כל צעד, `dry_run=True` כברירת מחדל |
| `services/local_pc_bridge/autopilot_router.py` | חדש | `~110 LOC` | `POST /pc/autopilot/run-plan` וחיבור ב-`local_pc_bridge/main.py` (`<= 200 LOC`) |
| `services/ops_agent_service/pc_autopilot_planner.py` | חדש | `~175 LOC` | מתכנן Vision→Steps מוגבל (`1..8` צעדים), `<untrusted_data>` ומיסוך PII |
| `services/ops_agent_service/agents_pc_autopilot.py` | חדש | `~115 LOC` | סוכן `#44` (`PCComputerUseAutopilotAgent`) וחיווט ב-`domain_router.py` |
| `services/mcp_server_service/tools_pc_autopilot.py` | חדש | `~145 LOC` | כלי MCP `#83` (`plan`, `status`, `propose_execute`, `abort`) + `tools_registry_phase36.py` |
| `services/hitl_service/policies.yaml` + `handlers_phase36.py` | עדכון/חדש | `<= 140 LOC` | מדיניות ו-handler `pc_autopilot_execute_plan` (`CRITICAL`, `allow_auto_approve: false`, `600s`, חתימת `AuditLedgerSigner`) |
| `services/notification_service/services/autopilot_commands.py` | חדש | `~160 LOC` | פקודת `/autopilot` עם תצוגת צעדים RTL, כפתור HITL ו-`abort` מהיר |
| `tests/test_phase36_pc_autopilot.py` | חדש | `~190 LOC` | בדיקות תכנון `1..8` צעדים, חסימת Hard Deny באמצע ריצה, קיצורים חסומים, Kill Switch, HITL `CRITICAL`, MCP `#83` ו-`/autopilot` |

## אבטחה ו-Zero-Trust
- **הגנת שכבות:** `127.0.0.1:8787` בלבד + חתימת `HMAC-SHA256` + `PC_AUTOPILOT_LIVE_ENABLED=false` כברירת מחדל + `dry_run=True` כברירת מחדל.
- **Per-Step Active Window Check:** לפני כל קליק או הקלדה ה-Bridge שואל את Windows מהו החלון הפעיל (`GetForegroundWindow`) ועוצר מיד אם הוא בחסימת Hard Deny-List (בנקים, מנהלי סיסמאות, UAC, Registry).
- **Safe Hotkey Allowlist:** מותרים רק קיצורי עבודה בטוחים (`Ctrl+C`, `Ctrl+V`, `Ctrl+S`, `Ctrl+Z`, `Ctrl+A`, `Ctrl+F`, `Enter`, `Tab`, `Esc`). קיצורי מערכת (`Alt+F4`, `Win+R`, `Ctrl+Alt+Del`) נדחים תמיד ב-`400`.
