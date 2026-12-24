# Proposal — `voice-macro-and-hitl-handsfree`

## Why
ל-`devworkspace-ops-crew` יש כבר סוכן קולי חי (`services/voice_agent/` מבוסס LiveKit + Gemini Live API + `/call` לרכב/בלוטות'), מנוע שגרות רב-מכשיריות (`smart-routines-context-macros`), ומנגנון אישור אנושי (`hitl_service`).
כיום, בשיחה קולית בזמן נהיגה ניתן בעיקר ליצור או לשלוף משימות SQLite בסיסיות — אי אפשר להפעיל שגרות (`morning_work`, `focus_mode`, `end_of_day`) או לאשר/לדחות פעולות `HITL` ממתינות בקול.
מטרת השינוי היא לאפשר **שליטה קולית מלאה ומאובטחת (Hands-Free)** להפעלת מאקרו ואישור/דחיית HITL ישירות מ-`voice_agent`, עם אכיפת `confirmed=True`, חסימת אישור עיוור לפעולות `CRITICAL` ללא קוד/אישור מפורש, וכלי MCP #60 (`voice_dispatch_macro`).

## What Changes
- **סכמות משותפות, Kafka ו-RBAC (`shared/`):**
  - יצירת `shared/schemas_voice_handsfree.py` (`<= 85 LOC`) עבור `VoiceMacroDispatchRequest`, `VoiceMacroDispatchResult`, `VoiceHitlDecisionRequest`, `VoiceHitlDecisionResult`.
  - הוספת `TOPIC_VOICE_HANDSFREE_EXECUTED = "voice.handsfree.executed"` ל-`shared/events_topics.py`.
  - רישום `voice_dispatch_macro` ב-`shared/rbac_matrix.py` (`admin` להרצה ואישור HITL, `operator` לתצוגה מקדימה `preview`).
- **סוכן קולי (`services/voice_agent/`):**
  - יצירת `services/voice_agent/tools_handsfree.py` (`<= 160 LOC`) עם פונקציות `dispatch_voice_macro` ו-`decide_voice_hitl` הדורשות `confirmed=True` וקריאת תקציר סיכון קולית לפני ביצוע.
  - חיווט הכלים ב-`services/voice_agent/tools.py` (`<= 200 LOC`) ועדכון הנחיות בטיחות ב-`services/voice_agent/prompts.py` (`<= 200 LOC`).
- **כלי MCP #60 (`services/mcp_server_service/`):**
  - יצירת `services/mcp_server_service/tools_voice_handsfree.py` (`<= 100 LOC`) החושף `voice_dispatch_macro` (תומך ב-`preview` ו-`execute` מאובטח) ורישום ב-`tools_registry_phase26.py`.

## Capabilities
### New Capabilities
- `voice-macro-and-hitl-handsfree`: הפעלת שגרות מאקרו ואישור/דחייה של פעולות HITL ממתינות מתוך `voice_agent` עם אישור קולי מפורש (`confirmed=True`), אירוע Kafka `voice.handsfree.executed`, וכלי MCP #60 (`voice_dispatch_macro`).

## Non-Goals / Out of Scope
- **אין לגעת ב-`app/`** (המונולית המורשת קפואה לחלוטין).
- אין לאפשר אישור אוטומטי (Auto-Approve) של פעולות `HIGH`/`CRITICAL` בשיחה קולית ללא אישור מפורש (`confirmed=True`) ותיאור מילולי של הפעולה.
- אין שינוי בפרוטוקול WebRTC של LiveKit או ב-PWA (`web/voice-pwa/`).

## Impact
- **שירותים מושפעים:** `shared/`, `services/voice_agent/`, `services/mcp_server_service/`.
- **בדיקות:** הוספת `tests/test_voice_macro_hitl_handsfree.py` (`<= 180 LOC`).
