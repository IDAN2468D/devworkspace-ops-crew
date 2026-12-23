# Proposal — `pc-live-vision-debugger`

## Why
כבר קיימים במערכת צילומי מסך דרך `local_pc_bridge`, סוכן `LocalPCOpsAgent` ב-`ops_agent_service`, ו-`smart-clipboard-relay` מ-PR #77 — אך הם עדיין לא מחוברים ללולאת אבחון אחת.
מטרת השינוי היא לאפשר למשתמש לכתוב בטלגרם בשפה טבעית (או `/debugscreen`) *"תבדוק מה השגיאה על המסך שלי"* או *"תסביר את הטרמינל הפעיל"*:
1. בקשת **HITL** קצרה לפני צילום החלון הפעיל (Zero-Trust Privacy — אין צילום מסך שקט ללא אישור).
2. `local_pc_bridge` מצלם את המסך/חלון הפעיל עם בדיקת חלונות רגישים (חסימת מנהלי סיסמאות, בנקים ו-Incognito לפי כותרת חלון).
3. שליחת התמונה ל-Gemini Vision דרך `ops_agent_service` לאבחון שגיאות קוד/טרמינל/K8s, והחזרת הסבר קצר + פקודת תיקון מוכנה להעתקה ישירה ל-Clipboard דרך `smart-clipboard-relay`.

## What Changes
- **סכמות משותפות, Kafka ו-RBAC (`shared/`):**
  - יצירת `shared/schemas_vision_debug.py` (`<= 80 LOC`) עבור `VisionDebugRequest`, `VisionDebugDiagnosis`.
  - הוספת `TOPIC_PC_VISION_DIAGNOSED = "pc.vision.diagnosed"` ל-`shared/events_topics.py`.
  - רישום `pc_vision_debug` ב-`shared/rbac_matrix.py` (`admin`-only + HITL חובה).
- **הגנת פרטיות ב-`local_pc_bridge` (`services/local_pc_bridge/`):**
  - הוספת פונקציית `is_sensitive_window_title` ב-`security_guard.py` (חסימת `1Password`, `Bitwarden`, `KeePass`, `InPrivate`, `Incognito`, `.env`).
- **סוכן וכלי MCP #58 (`services/ops_agent_service/` + `services/mcp_server_service/`):**
  - יצירת `services/ops_agent_service/agents_vision_debug.py` (`<= 160 LOC`) לניתוח צילום המסך, זיהוי שגיאה, ויצירת פקודת תיקון מסוננת סודות.
  - יצירת `services/mcp_server_service/tools_vision_debug.py` (`<= 110 LOC`) ורישום ב-`tools_registry_phase25.py`.
  - הוספת routing ל-`ops_run_helpers.py` (לביטויים כמו *"מה השגיאה על המסך"*, *"תצלם ותנתח מסך"*).

## Capabilities
### New Capabilities
- `pc-live-vision-debugger`: אבחון שגיאות מסך/טרמינל חי מ-`local_pc_bridge` עם HITL gate, חסימת חלונות רגישים, ניתוח Gemini Vision, העתקת תיקון ל-Clipboard, וכלי MCP #58 (`pc_vision_debug`).

## Non-Goals / Out of Scope
- **אין לגעת ב-`app/`** (המונולית המורשת קפואה לחלוטין).
- אין שמירת צילומי מסך בדיסק לאורך זמן או ב-Kafka (זיכרון זמני בלבד למחזור הבקשה).
- אין הקלדה או הרצה אוטומטית של פקודת התיקון בטרמינל — רק הצגת פתרון והעתקה אופציונלית ל-Clipboard.

## Impact
- **שירותים מושפעים:** `shared/`, `services/local_pc_bridge/`, `services/ops_agent_service/`, `services/mcp_server_service/`.
- **בדיקות:** הוספת `tests/test_pc_live_vision_debugger.py` (`<= 180 LOC`).
