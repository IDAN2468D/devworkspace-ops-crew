# Master Prompt — Phase 17: Autonomous Resilience, Multimodal Ops & Verifiable Governance (`devworkspace-ops-crew`)

> **יעד ביצוע:** Antigravity / Jules / Coding Agent  
> **ענף יעד:** `feat/phase17-resilience-multimodal-governance`  
> **מקורות אמת (כבר מעודכנים בריפו):** `AGENTS.md`, `docs/PRD.md` (Phase 17), `docs/SPEC.md` (Phase 17), `docs/PLAN.md` (Phase 17), `docs/STATE.md`

---

## משימה

ממש מקצה לקצה את **Phase 17** ב-`devworkspace-ops-crew` לפי מסמכי ה-Spec-First שכבר הוטמעו ב-`docs/PRD.md`, `docs/SPEC.md` ו-`docs/PLAN.md`.  
כלל השינויים חייבים לשמור על תאימות מלאה ל-`518` הבדיקות הקיימות, על `80/80` תרחישי ה-Evals הקיימים (עם הרחבה ל-`90/90`), על עבודה אופליין מלאה (`in_memory_fallback` ללא תלות ברשת חיצונית), ועל כללי `AGENTS.md`.

---

## כללי ברזל (חובה לפני כל כתיבת קוד)

1. **תקרת 200 שורות קוד (`<=200 LOC`):** כל קובץ Python חדש או מעודכן תחת `services/`, `shared/`, `evals/` ו-`tests/` חייב להיות **עד 200 שורות** (`scripts/check_line_limits.py` חייב לעבור עם `0` חריגות).
2. **אפס עריכות ב-`app/`:** אין לגעת בתיקיית המונולית המורשת `app/` (`git diff --name-only app/` חייב להישאר ריק).
3. **אבטחה ו-HITL Zero-Bypass:**
   - אין להעביר סודות (`password`, `api_key`, `token`, `secret`) ב-`form` mode של MCP Elicitation — אך ורק `url` mode.
   - `chaos_injector.py` חייב להיות כבוי כברירת מחדל (`CHAOS_ENABLED=false`) ולזרוק `PermissionError` ב-`APP_ENV=prod`.
   - כל תשובה מסוכן A2A חיצוני חייבת לעבור עטיפת `<untrusted_data>` דרך `guardrails.py` ואימות Allowlist + JWS.
   - קידום פרומפטים (`prompt_promote_proposal`) והרחבת תקציב ב-`100%` מחייבים אישור `HITL v2` (`allow_auto_approve: false`).
4. **לעולם אל תעלה סודות ל-Git:** אין לשנות או לקמט את `.env` או `secrets/` (עדכן רק את `.env.example` ו-`infra/k8s/base/configmap.yaml`).

---

## שלבי מימוש נדרשים (`17.0` עד `17.8`)

### שלב 17.0 — סכמות ואירועי Kafka (`shared/`)
- צור `shared/schemas_phase17.py` (`<=200 LOC`) עם מודלי Pydantic v2:
  - `ElicitationRequestState`, `TimeTravelForkRequest`, `TimeTravelDiffResult`, `VisionFrameEnvelope`, `PromptOptimizationProposal`, `TenantBudgetDecision`, `ChaosFaultConfig`, `GameDayScorecard`, `SignedAuditReceipt`, `RemoteA2AAgentCard`.
- עדכן `shared/events_topics.py` (`<=200 LOC`) ב-4 נושאי Kafka חדשים:
  - `eval.regression.detected`, `budget.threshold.breached`, `chaos.gameday.completed`, `audit.receipt.signed`.

### שלב 17.1 — Track 1: MCP URL-Mode Elicitation & Gateway Enforcement
- צור `services/mcp_server_service/elicitation_store.py` (`<=200 LOC`):
  - `requestState` מבוזר על Redis (`mcp:elicit:{request_id}`, TTL `300s`) עם חתימת `HMAC-SHA256` ו-`InMemoryElicitationStore` לבדיקות אופליין.
  - `create_url_elicitation(...)` עם חסימת שדות סודיים ב-`form` mode, ו-`consume_elicitation_response(...)` idempotent (`accept` / `decline` / `cancel`).
  - חווט ל-`services/mcp_server_service/protocol_2026.py` ו-`server.py` (`<=200 LOC`).
- צור `services/api_gateway/mcp_routing_middleware.py` (`<=200 LOC`) וחווט ב-`services/api_gateway/main.py`:
  - אכיפת Rate-Limit לפי `(tenant_id, Mcp-Name)` ו-Response Cache לפי `Mcp-Method`/`Mcp-Name`/`ttlMs`/`cacheScope` (`private` מבודד `tenant_id`) ללא פרסור גוף JSON-RPC.
- כתוב `tests/test_phase17_elicitation_gateway.py` (`<=200 LOC`).

### שלב 17.2 — Track 2: AG-UI Time-Travel Debugger & Fork-and-Replay
- צור `services/audit_service/time_travel.py` (`<=200 LOC`) וחשוף ב-`services/audit_service/main.py`:
  - `GET /audit/traces/{trace_id}/checkpoints`
  - `POST /audit/traces/{trace_id}/fork` (`dry_run=True` כברירת מחדל, החלת `state_patch` + `model_override`, החזרת `TimeTravelDiffResult`).
- צור `services/api_gateway/ag_ui_timetravel.py` (`<=200 LOC`) וחווט ב-`services/api_gateway/main.py`:
  - `POST /api/v1/ag-ui/fork` (`text/event-stream` עם `RUN_STARTED`, `STATE_DELTA`, `A2UI_SURFACE_UPDATE`, `RUN_FINISHED` ואכיפת RBAC `developer`/`admin`).
- עדכן את `web/control-plane/` (`index.html`, `styles.css`, `app.js`) עם פאנל **Time-Travel Timeline & Fork Diff** בעברית RTL.
- כתוב `tests/test_phase17_time_travel.py` (`<=200 LOC`).

### שלב 17.3 — Track 3: Voice PWA Live Vision & Screen-Share Ops
- צור `services/voice_agent/vision_bridge.py` (`<=200 LOC`) וחווט ב-`services/voice_agent/worker.py`:
  - קליטת LiveKit Video Track עם Rate-Cap של `<=1 fps` וגודל פריים `<=512KB` (עיבוד בזיכרון בלבד, ללא שמירה בדיסק).
  - `VisionFrameGuard` + כלי `diagnose_shared_screen(summary_he, suspected_service)` לניתוב אבחוני Read-Only ל-`IncidentSREAgent` / `QAPlaywrightAndE2EAgent` (פעולות משנות-מצב נשארות מאחורי `confirmed=True`).
- עדכן `web/voice-pwa/` בכפתור Opt-in **"שתף מסך / מצלמה"** ואינדיקטור שידור חי ברור.
- כתוב `tests/test_phase17_voice_vision.py` (`<=200 LOC`).

### שלב 17.4 — Track 4: Closed-Loop Prompt & Router Self-Optimizer
- צור `services/ops_agent_service/prompt_optimizer.py` (`<=200 LOC`):
  - מאזין ל-`eval.online.drift_detected` / `eval.regression.detected`, מייצר עד `3` מועמדי פרומפט/ניתוב, מריץ ב-`ShadowCanaryRouter` (`side_effects_allowed=False`) + דגימת `evals/runner.py --strict`, ורק בשיפור `>= +0.05` ללא רגרסיית אבטחה מגיש בקשת HITL (`prompt_promote_proposal`).
- הוסף מדיניות `prompt_promote_proposal` (`risk_level: MEDIUM`, `allow_auto_approve: false`, `ttl_seconds: 3600`) ל-`services/hitl_service/policies.yaml`.
- כתוב `tests/test_phase17_prompt_optimizer.py` (`<=200 LOC`).

### שלב 17.5 — Track 5: Per-Tenant Token Hard-Caps & Auto-Downgrade
- צור `services/ops_agent_service/budget_enforcer.py` (`<=200 LOC`) וחווט ב-`model_router.py` וב-`telemetry.py`:
  - מעקב Redis Sliding Window (`budget:{tenant_id}:daily` ו-`budget:run:{run_id}` + In-Memory Fallback).
  - `<75%`: `allow` | `75%..99%`: `downgrade` אוטומטי ל-`gemini-3.5-flash-lite` + אירוע `budget.threshold.breached` | `>=100%`: `halt` + פתיחת בקשת HITL להרחבת תקציב.
  - מדדי Prometheus: `ops_tenant_budget_utilization_ratio`, `ops_budget_downgrades_total`, `ops_budget_halts_total`.
- כתוב `tests/test_phase17_budget_enforcer.py` (`<=200 LOC`).

### שלב 17.6 — Track 6: Agentic Chaos & GameDay Engine
- צור `services/ops_agent_service/chaos_injector.py` (`<=200 LOC`):
  - `CHAOS_ENABLED=false` כברירת מחדל, חסימה קשיחה ב-`APP_ENV=prod` (`PermissionError`), תמיכה ב-`mcp_timeout`, `llm_429`, `redis_disconnect`, `dlq_flood` עם TTL `<=300s`.
- צור `evals/chaos_gameday.py` (`<=200 LOC`):
  - מריץ `run_chaos_gameday()` דטרמיניסטי, מודד MTTR והתאוששות Circuit Breakers, ומעדכן `GameDayScorecard` (`0..100`) ב-`service_catalog.py`.
- כתוב `tests/test_phase17_chaos_gameday.py` (`<=200 LOC`).

### שלב 17.7 — Track 7: Cryptographic HITL Ledger & Outbound A2A Client Mesh
- צור `services/audit_service/ledger_signer.py` (`<=200 LOC`) וחווט ב-`services/audit_service/main.py` וב-`api_gateway`:
  - שרשור `chain_hash = SHA256(prev_hash + ":" + payload_hash)` + חתימת `JWS` לכל החלטת `HIGH`/`CRITICAL` (`hitl.action.decided` / `hitl.action.undone`).
  - נקודת אימות `GET /audit/verify-chain?tenant_id=...` המזהה כל חריגה או מחיקה (`valid`, `broken_at_index`).
- צור `services/ops_agent_service/a2a_client_mesh.py` (`<=200 LOC`):
  - גילוי סוכנים מרוחקים מתוך `A2A_ALLOWED_PEERS` (Allowlist קשיח) דרך `/.well-known/agent-card.json`, אימות JWS, הנפקת טוקן מואצל מצומצם דרך `shared/token_exchange.py` (`RFC 8693`), ושליחה ל-`/api/v1/a2a/tasks` עם עטיפת `<untrusted_data>`.
- כתוב `tests/test_phase17_ledger_a2a_mesh.py` (`<=200 LOC`).

### שלב 17.8 — תשתית, תצפיתיות, Evals ואימות מלא
- עדכן `.env.example`, `docker-compose.yml` ו-`infra/k8s/base/configmap.yaml` במשתני Phase 17 (`ELICITATION_TTL_SECONDS`, `VOICE_VISION_MAX_FPS`, `PROMPT_OPTIMIZER_MIN_GAIN`, `TENANT_DAILY_TOKEN_CAP`, `RUN_TOKEN_CAP`, `CHAOS_ENABLED`, `AUDIT_LEDGER_SIGNING_KEY`, `A2A_ALLOWED_PEERS`).
- הוסף פאנלים `29–32` ב-`infra/grafana/provisioning/dashboards/ops_crew_overview.json`, תיקייה `17` ב-Postman, ו-10 תרחישי Evals חדשים ב-`evals/datasets/` (סה"כ **90/90**).
- עדכן את סימוני `[x]` ב-`docs/PLAN.md` וב-`docs/STATE.md` רק לאחר שכל שערי האימות עוברים.

---

## פקודות אימות חובה לפני סיום (Windows / CI)

```bash
cmd /c uv run --with-requirements requirements.txt python scripts/check_line_limits.py
cmd /c uvx ruff check .
cmd /c uv run --with-requirements requirements.txt pytest tests/ -v
cmd /c uv run --with-requirements requirements.txt python -m evals.runner --mode deterministic --strict
cmd /c docker compose config -q
cmd /c kubectl kustomize infra/k8s/overlays/local > nul
cmd /c kubectl kustomize infra/k8s/overlays/prod > nul
git diff --name-only app/
```

## תוצר סופי נדרש בסיום הריצה
- טבלת סיכום של כל הקבצים שנוצרו/עודכנו + מספר שורות (`<=200 LOC`).
- פלט אימות של כל 8 הפקודות למעלה (0 שגיאות, 90/90 Evals, 0 שינויים ב-`app/`).
