# Design — `meeting-to-action-autopilot` (Phase 35E)

## ארכיטקטורה וזרימת נתונים
```text
[Telegram: /meet summarize | actions | followup]
        │
        ▼
[meet_commands.py] ──► [MCP #82: meeting_action_autopilot] ──► [meeting_autopilot.py]
                                      │                               ├── <untrusted_data source="meeting_transcript">
                                      │                               ├── Decisions + Owners + Deadlines + Risks (HE/EN)
                                      │                               └── SQLite Meeting Store (tenant_id)
                                      └── (propose_followup_bundle) ──► [HITL: meeting_followup_bundle (MEDIUM)]
```

## מיפוי קבצים ותקרת `<= 200 LOC`
| קובץ | פעולה | תקרת שורות צפויה | אחריות |
| :--- | :--- | :--- | :--- |
| `shared/schemas_phase35_meeting.py` | חדש | `~125 LOC` | סכמות `MeetingActionItem`, `MeetingSummaryReport`, `MeetingFollowupBundle` |
| `services/ops_agent_service/meeting_autopilot.py` | חדש | `~185 LOC` | חילוץ החלטות/משימות/סיכונים, הגנת Injection ושמירה מבודדת `tenant_id` |
| `services/ops_agent_service/agents_meeting_autopilot.py` | חדש | `~115 LOC` | סוכן `#43` (`MeetingActionAutopilotAgent`) וחיווט ב-`domain_router.py` |
| `services/mcp_server_service/tools_meeting_autopilot.py` | חדש | `~145 LOC` | כלי MCP `#82` (`summarize`, `extract_actions`, `list_meetings`, `propose_followup_bundle`) |
| `services/hitl_service/policies.yaml` + `handlers_phase35.py` | עדכון | `<= 200 LOC` | מדיניות ו-handler ל-`meeting_followup_bundle` (`MEDIUM`, `allow_auto_approve: false`) |
| `services/notification_service/services/meet_commands.py` | חדש | `~155 LOC` | פקודת `/meet` בעברית RTL עם `try/except` מלא |
| `tests/test_phase35_meeting_autopilot.py` | חדש | `~185 LOC` | בדיקות חילוץ משימות HE/EN, הגנת Injection, HITL, MCP `#82` ו-`/meet` |
