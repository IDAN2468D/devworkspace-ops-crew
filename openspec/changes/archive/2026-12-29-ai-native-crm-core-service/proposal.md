# Proposal: Phase 40 — AI-Native CRM Core Service (`ai-native-crm-core-service`)

## למה השינוי נחוץ?
למערכת `devworkspace-ops-crew` כבר קיימים שירותי SaaS ליבה (`saas-tenant-onboarding-vault`, `billing-service :8014`) וסוכני תקשורת (`Gmail`, `Calendar`, `Meeting Intel`, `Telegram`), אך אין עדיין מאגר CRM פנימי ומאוחד לניהול לידים, אנשי קשר, חברות, צינור עסקאות (`Deals Pipeline`) וציר זמן של אינטראקציות פר-`tenant_id`.

Phase 40 מקים את מיקרוסרוויס הליבה **`crm-service` (`:8015`)** עם **MCP Tool `#86` (`crm_core_ops`)**, **Agent `#47` (`CRMCorePipelineAgent`, דומיין `crm_ops`)**, פקודת טלגרם **`/crm`** עם כרטיסי Pipeline ב-HTML, ואירועי Kafka בזמן אמת — כתשתית לשלב הבא של סוכני Cadences ו-Kanban Portal.

## מה כולל השינוי?
1. **מיקרוסרוויס `services/crm_service/` (`FastAPI`, פורט פנימי `:8015`):**
   - ניהול ישויות ליבה מבודדות `tenant_id`: `Company`, `Contact`, `Lead`, `Deal` (`new` → `qualified` → `proposal` → `negotiation` → `won` / `lost`) ו-`Activity` (שיחות, מיילים, פגישות, הערות).
   - תמיכה ב-PostgreSQL (`crm_db` / SQLAlchemy + Alembic) עם fallback דטרמיניסטי בזיכרון ל-CI/טסטים, ונקודת `GET /health`.
   - מניעת התנגשות פורטים ב-`docker-compose.yml`: פורט קונטיינר ו-K8s הוא `8015`, ופורט Host ב-Compose הוא `${CRM_SERVICE_HOST_PORT:-8016}:8015` (כיוון ש-`search-service` ממפה `8015:8005`).
2. **אירועי Kafka ו-Gateway Proxy:**
   - נושאי Kafka חדשים: `crm.lead.created`, `crm.deal.stage_changed`, `crm.activity.logged`.
   - ניתוב מאובטח דרך `api-gateway` (`/api/v1/crm/*`) עם אכיפת `JWT`, `RBAC` ובידוד `tenant_id`.
3. **MCP Tool `#86` (`crm_core_ops`), HITL v2 ו-Agent `#47`:**
   - קריאה (`Read-Only`, `executed_write=False`): `pipeline`, `leads`, `deal`, `timeline`, `search`.
   - כתיבה מבוקרת (`HITL v2`): `propose_create_lead` (`MEDIUM`, `operator`/`admin`), `propose_stage_transition` (`HIGH` לשלבי ביניים; `CRITICAL` ל-`won`/`lost` או עסקה `>= 50,000` ש"ח עם `admin` בלבד, `allow_auto_approve=False`, `ttl=600s` וחתימת `AuditLedgerSigner`).
   - סוכן `#47` (`CRMCorePipelineAgent`) מחובר ל-`domain_router.py` (`crm_ops`).
4. **פקודת טלגרם `/crm`:**
   - `/crm [pipeline | leads | deal <id> | add <name> | stage <deal_id> <stage>]` עם כרטיסי HTML מוגני XSS וכפתורי Inline.

## Non-Goals / Out of Scope
- **0 שינויים במונוליט `app/`** (`git diff --name-only app/` חייב להישאר ריק).
- אין שליחת מיילים אוטומטית החוצה ללידים בשלב זה (שייך ל-`ai-crm-agents-and-cadences`).
- אין בניית ממשק Kanban מלא ב-`web/` בשלב זה (שייך ל-`saas-portal-api-keys-kanban`).
- כל מודול Python חדש או ערוך תחת `services/`, `shared/` ו-`evals/` חייב לעמוד ב-`<= 200 LOC`.
