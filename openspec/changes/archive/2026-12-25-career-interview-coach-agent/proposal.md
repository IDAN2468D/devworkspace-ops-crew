# Proposal — `career-interview-coach-agent` (Phase 34B)

## Why
ב-`devworkspace-ops-crew` יש כבר 37 סוכנים לתפעול, פיתוח, אבטחה, פיננסים וקניות, אך אין דומיין או סוכן ל**קריירה, התאמת משרות וראיונות עבודה** — למרות שלפרויקט יש חיבורים ל-GitHub, Gmail, Drive וטלגרם.

מטרת השינוי (**Phase 34B — סוכן `#39` `CareerInterviewCoachAgent` + כלי MCP `#77` `career_interview_coach` + פקודת `/career` בטלגרם**) היא לספק מאמן קריירה וראיונות טכניים אישי:
1. השוואת תיאור משרה מול כישורים ופרויקטים ב-GitHub עם **ציון התאמה (`0–100`)** ומיפוי פערי ידע מדויק.
2. הכנת **בולטים מותאמים לקורות חיים** וטיוטת פנייה למגייס/מנהל מגייס (דרך שער HITL `career_outreach_draft`).
3. **סימולציות ראיון טכני / System Design / Python / AI Agents** אינטראקטיביות בטלגרם עם שאלה + מחוון בדיקה (Rubric) + פידבק מובנה.
4. **מעקב משרות (`Application Pipeline`)** מבודד פר-`tenant_id` (`Saved → Applied → Interview → Offer / Rejected`).

## What Changes
- **סכמות משותפות, Kafka ו-RBAC (`shared/`):**
  - יצירת `shared/schemas_phase34_career.py` (`<= 130 LOC`) עבור `JobMatchRequest`, `JobMatchReport`, `InterviewDrillQuestion`, `CareerApplicationRecord` ו-`CareerOutreachDraftRequest`.
  - הוספת נושא Kafka `TOPIC_CAREER_DRILL_COMPLETED = "career.drill.completed"` ל-`shared/events_topics.py`.
  - רישום כלי MCP `#77` (`career_interview_coach`) ב-`shared/rbac_matrix.py` (`viewer` ל-Read-Only `match_job`/`interview_drill`/`list_applications`; `developer`/`admin` ל-`track_application`/`propose_outreach_draft`).
- **מנוע התאמת משרות, ראיונות ו-Pipeline (`services/ops_agent_service/`):**
  - יצירת `services/ops_agent_service/career_coach.py` (`<= 185 LOC`): התאמת תיאור משרה מול פרופיל מיומנויות (`matched_skills`, `missing_skills`, `fit_score 0–100`, `tailored_cv_bullets`), מחולל שאלות ראיון לפי נושא (`system_design`, `python_backend`, `ai_agents`, `kubernetes`), ומעקב משרות ב-SQLite/DB עם אתחול טבלה אוטומטי ובידוד `tenant_id`.
  - יצירת `services/ops_agent_service/agents_career.py` (`<= 120 LOC`, סוכן `#39` `CareerInterviewCoachAgent`) וחיווט ב-`domain_router.py`.
- **כלי MCP `#77`, מדיניות HITL ופקודת `/career` בטלגרם:**
  - יצירת `services/mcp_server_service/tools_career.py` (`<= 145 LOC`), הרחבת `tools_registry_phase34.py` (`76 -> 77`).
  - הוספת מדיניות `career_outreach_draft` ב-`services/hitl_service/policies.yaml` (`risk_level: MEDIUM`, `allow_auto_approve: false`, `ttl_seconds: 900`).
  - יצירת `services/notification_service/services/career_commands.py` (`<= 165 LOC`) עבור `/career match <תיאור>`, `/career interview [נושא]`, `/career track <חברה> <תפקיד>`, `/career list` עם `try/except` מלא וחיווט ב-`command_router.py` + עדכון `Dockerfiles`.

## Capabilities
### New Capabilities
- `career-interview-coach-agent`: התאמת משרות מול כישורים ו-GitHub (`0–100`), סימולציות ראיון טכני ו-System Design, מעקב משרות פר-Tenant, טיוטות פנייה מאחורי HITL, סוכן `#39`, כלי MCP `#77` ופקודת `/career` בטלגרם.

## Non-Goals / Out of Scope
- **אין לגעת ב-`app/`** (המונולית המורשת קפואה לחלוטין).
- **אין שליחת קורות חיים או מייל אוטומטית:** כל פנייה למגייס (`career_outreach_draft`) חסומה ל-Auto-Approve (`allow_auto_approve: false`).
- אין להמציא ניסיון תעסוקתי, תארים או פרויקטים שאינם קיימים בנתוני המשתמש.
- אין לשבור חוזים קיימים של כלי MCP `#1–#76` או פקודות טלגרם קיימות.

## Impact
- **שירותים מושפעים:** `shared/`, `services/ops_agent_service/`, `services/mcp_server_service/`, `services/hitl_service/`, `services/notification_service/`.
- **בדיקות והערכות:** `tests/test_phase34_career_coach.py` (`<= 195 LOC`) + תרחישי Eval דטרמיניסטיים ב-`evals/datasets/`.
