# Proposal — `meeting-to-action-autopilot` (Phase 35E)

## Why
סיכומי פגישות, תמלולים והערות קוליות הולכים לאיבוד בלי תרגום מיידי למשימות, אחראים ותאריכי יעד. הוספת סוכן `#43` (`MeetingActionAutopilotAgent`) מחברת בין תמלול פגישה לבין חילוץ החלטות, אחראים וסיכונים, סנכרון עובדות מתמשכות לזיכרון, והכנת חבילת המשך בלחיצה אחת בטלגרם דרך שער HITL.

## What Changes
- הוספת `shared/schemas_phase35_meeting.py`, נושא Kafka `TOPIC_MEETING_ACTIONS_EXTRACTED = "meeting.actions.extracted"`, ורישום RBAC עבור `meeting_action_autopilot`.
- הקמת מנוע `services/ops_agent_service/meeting_autopilot.py` וסוכן `#43` (`MeetingActionAutopilotAgent`) ב-`agents_meeting_autopilot.py` לחילוץ החלטות, פריטי פעולה (`owner`, `due_date`, `priority`) וסיכונים מתמלולי עברית/אנגלית עם עטיפת `<untrusted_data source="meeting_transcript">`.
- הוספת כלי MCP `#82` (`meeting_action_autopilot`, `81 -> 82`) ב-`tools_meeting_autopilot.py` ו-`tools_registry_phase35.py`.
- הוספת מדיניות ו-handler `meeting_followup_bundle` (`MEDIUM`, `allow_auto_approve: false`, `ttl_seconds: 900`) ב-`hitl_service`.
- הוספת פקודת טלגרם `/meet summarize|actions|followup` ב-`services/notification_service/services/meet_commands.py`.

## Impact & Guardrails
- תקרת `<= 200 LOC` לכל מודול Python, אפס עריכות ב-`app/`.
- בידוד `<untrusted_data source="meeting_transcript">` נגד Indirect Prompt Injection מתוך תמלולי פגישות.
- אפס שליחת מיילים או זימוני יומן אוטומטית ללא אישור HITL (`allow_auto_approve: false`).
