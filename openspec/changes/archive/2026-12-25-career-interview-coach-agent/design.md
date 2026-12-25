# Design — `career-interview-coach-agent` (Phase 34B)

## ארכיטקטורה וזרימת נתונים
```text
[Telegram: /career match | interview | track | list]  /  [OpsSupervisor -> CareerInterviewCoachAgent #39]
        │
        ▼
[career_commands.py] ──► [MCP Tool #77: career_interview_coach] ──► [career_coach.py]
                                         │                                ├── <untrusted_data> Job Fit 0-100 + CV Bullets
                                         │                                ├── Interview Drills (System Design / Python / AI / K8s)
                                         │                                └── Application Pipeline DB (SQLite/PG, tenant-isolated)
                                         │
                                         └── (propose_outreach_draft) ──► [HITL: career_outreach_draft (MEDIUM, no auto-approve)]
```

## מיפוי קבצים ותקרת `<= 200 LOC`
| קובץ | פעולה | תקרת שורות צפויה | אחריות |
| :--- | :--- | :--- | :--- |
| `shared/schemas_phase34_career.py` | חדש | `~125 LOC` | סכמות `JobMatchRequest`, `JobMatchReport`, `InterviewDrillQuestion`, `CareerApplicationRecord`, `CareerOutreachDraftRequest` |
| `shared/events_topics.py` | עדכון | `<= 190 LOC` | הוספת `TOPIC_CAREER_DRILL_COMPLETED = "career.drill.completed"` |
| `shared/rbac_matrix.py` | עדכון | `<= 200 LOC` | רישום `career_interview_coach` |
| `services/ops_agent_service/career_coach.py` | חדש | `~185 LOC` | התאמת משרה (`0–100`), מחולל שאלות ראיון ומחוון, ו-Pipeline משרות פר-`tenant_id` עם אתחול טבלה אוטומטי |
| `services/ops_agent_service/agents_career.py` | חדש | `~115 LOC` | סוכן `#39` (`CareerInterviewCoachAgent`) וחיווט ב-`domain_router.py` |
| `services/mcp_server_service/tools_career.py` | חדש | `~140 LOC` | מימוש MCP Tool `#77` (`match_job`, `interview_drill`, `track_application`, `list_applications`, `propose_outreach_draft`) |
| `services/mcp_server_service/tools_registry_phase34.py` | עדכון | `<= 150 LOC` | צירוף `#77` לצד `#76` (`75 -> 77`) |
| `services/hitl_service/policies.yaml` | עדכון | YAML | הוספת `career_outreach_draft` (`MEDIUM`, `allow_auto_approve: false`, `ttl_seconds: 900`) |
| `services/notification_service/services/career_commands.py` | חדש | `~160 LOC` | פקודת `/career match|interview|track|list` עם עיצוב RTL ו-`try/except` מלא |
| `services/{notification,mcp_server,ops_agent}_service/Dockerfile` | עדכון | Dockerfile | העתקת `career_coach.py`, `tools_career.py`, `career_commands.py` |
| `tests/test_phase34_career_coach.py` | חדש | `~190 LOC` | בדיקות Job Match, Interview Drills, Tenant Isolation, HITL, MCP `#77` ו-`/career` |

## אבטחה, Guardrails ו-Observability
- **Indirect Prompt Injection:** תיאורי משרה חיצוניים עטופים תמיד ב-`<untrusted_data source="job_posting">`.
- **Zero Fabrication & Zero Auto-Apply:** הסוכן אינו ממציא ניסיון ואינו שולח מיילים/פניות בלי אישור HITL (`allow_auto_approve: false`).
- **אפס שינויים ב-`app/`:** המונולית המורשת נשמרת ללא עריכות.
