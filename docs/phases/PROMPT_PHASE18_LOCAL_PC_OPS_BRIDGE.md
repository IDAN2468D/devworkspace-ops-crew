# Master Prompt — Phase 18: Local PC Ops Bridge (Layer 1: Safe Files, Apps & Governed PowerShell) (`devworkspace-ops-crew`)

> **יעד ביצוע:** Antigravity / Jules / Coding Agent  
> **ענף יעד:** `feat/phase18-local-pc-ops-bridge`  
> **מקורות אמת (כבר מעודכנים בריפו):** `AGENTS.md`, `docs/PRD.md` (Phase 18), `docs/SPEC.md` (Phase 18), `docs/PLAN.md` (Phase 18), `docs/STATE.md`

---

## משימה

ממש מקצה לקצה את **Phase 18 (שכבה 1)** ב-`devworkspace-ops-crew` לפי מסמכי ה-Spec-First ב-`docs/PRD.md`, `docs/SPEC.md` ו-`docs/PLAN.md`: גשר מקומי מאובטח ל-Windows (`services/local_pc_bridge/`) החשוף דרך `mcp_server_service`, נשלט ע"י `LocalPCOpsAgent` (סוכן #34) ופקודות טלגרם `/pc status|apps|stop`, ומוגן ב-Zero-Trust (Allowlists קשיחים, HITL v2, חתימת Ledger ו-Kill Switch מיידי).

---

## כללי ברזל (חובה לפני כל כתיבת קוד)

1. **תקרת 200 שורות קוד (`<=200 LOC`):** כל קובץ Python חדש או מעודכן תחת `services/`, `shared/`, `evals/` ו-`tests/` חייב להיות **עד 200 שורות** (`scripts/check_line_limits.py` חייב לעבור עם `0` חריגות).
2. **אפס עריכות ב-`app/`:** אין לגעת בתיקיית המונולית המורשת `app/` (`git diff --name-only app/` חייב להישאר ריק).
3. **Zero-Trust Security (אין לעגל פינות):**
   - `services/local_pc_bridge/main.py` חייב להאזין אך ורק ל-`127.0.0.1` (זרוק `ValueError` אם מנסים להגדיר `0.0.0.0`).
   - **Zero Arbitrary Shell Execution:** אין לקבל פקודות PowerShell חופשיות — אך ורק `command_alias` מ-`PC_ALLOWED_PS_ALIASES` עם `shell=False` וחסימת תווי Shell (`;`, `|`, `&`, `` ` ``, `$()`, `>`, `<`, `EncodedCommand`, `iex`).
   - **Path Traversal & Hard Deny-List:** כל נתיב עובר `Path.resolve()` ונבדק שהוא בתוך `PC_ALLOWED_ROOTS` ולא נוגע ב-`C:\Windows`, `System32`, `.ssh`, `.env`, `secrets`, או Chrome `User Data`.
   - **אימות HMAC אנטי-Replay:** כל בקשה ל-Bridge (למעט `GET /health`) מחייבת `X-PC-Bridge-Timestamp` (`<=60s`) ו-`X-PC-Bridge-Signature` (`HMAC-SHA256` ב-`hmac.compare_digest`).
   - **HITL Zero-Bypass:** `pc_run_powershell_alias` נעול כ-`CRITICAL` (`allow_auto_approve: false`, `dry_run_preview` חובה, חתום ב-`ledger_signer.py`); `pc_file_organize` ו-`pc_app_launch` ברמת `MEDIUM`.
   - **לעולם אל תעלה סודות ל-Git:** שמור `PC_BRIDGE_SECRET` רק ב-`.env.example` וב-`infra/k8s/base/secret.example.yaml` (לא ב-`configmap.yaml`).
4. **בדיקות אופליין נקיות:** כל הבדיקות חייבות לרוץ עם `InMemoryPCBridgeClient` ו-`tmp_path` בלבד — ללא פתיחת אפליקציות אמיתיות או הרצת PowerShell חי ב-CI.

---

## שלבי מימוש נדרשים (`18.0` עד `18.4`)

### שלב 18.0 — סכמות ונושאי Kafka (`shared/`)
- צור `shared/schemas_phase18.py` (`<=200 LOC`) עם מודלי Pydantic v2:
  - `PCBridgeHealth`, `PCFileListRequest`, `PCFileReadRequest`, `PCFileMoveRequest`, `PCAppLaunchRequest`, `PCPowerShellRequest`, `PCSystemStats`, `PCExecutionResult`.
- עדכן `shared/events_topics.py` (`<=200 LOC`) ב-3 נושאי Kafka חדשים:
  - `pc.action.requested`, `pc.action.executed`, `pc.bridge.killed`.

### שלב 18.1 — Track 1: Native Windows Local PC Bridge (`services/local_pc_bridge/`)
- צור `services/local_pc_bridge/__init__.py` ו-`config.py` (`<=200 LOC`):
  - הגדרות `PC_BRIDGE_HOST="127.0.0.1"`, `PC_BRIDGE_PORT=8787`, `PC_BRIDGE_SECRET`, `PC_ALLOWED_ROOTS`, `PC_ALLOWED_APPS` (`vscode`, `chrome`, `antigravity`, `spotify`, `terminal`, `notepad`), `PC_ALLOWED_PS_ALIASES` (`git_status`, `docker_ps`, `disk_usage`, `clean_temp`, `sys_info`, `top_procs`).
- צור `services/local_pc_bridge/security_guard.py` (`<=200 LOC`):
  - `validate_path_in_allowlist`, `validate_powershell_alias`, `verify_bridge_hmac`, ו-`KillSwitchState` (כאשר `killed=True`, כל הנתיבים למעט `/health` מחזירים `503`).
- צור `services/local_pc_bridge/executors.py` (`<=200 LOC`):
  - `list_files`, `read_text_file` (`<=64KB` + מיסוך PII/סודות), `move_file` (`dry_run=True` preview), `launch_app`, `run_ps_alias` (`shell=False`, `timeout<=30`), `get_system_stats` (עם Fallback בטוח ללא `psutil`).
- צור `services/local_pc_bridge/main.py` (`<=200 LOC`):
  - FastAPI app עם Endpoints: `GET /health`, `GET /pc/stats`, `POST /pc/files/list`, `POST /pc/files/read`, `POST /pc/files/move`, `POST /pc/apps/launch`, `POST /pc/powershell/run`, `POST /pc/kill`.
- צור `scripts/start_pc_bridge.ps1` להפעלה מהירה על Windows.
- כתוב `tests/test_phase18_pc_bridge_security.py` (`<=200 LOC`) הבודק: חסימת `0.0.0.0`, Path Traversal (`../`), Hard Deny-List (`.env`/`.ssh`/`System32`), חסימת PowerShell גולמי/מטא-תווים, אימות HMAC + Replay, ו-Kill Switch (`503`).

### שלב 18.2 — Track 2: MCP Gateway PC Tools & HITL v2 Governance
- צור `services/mcp_server_service/tools_pc_bridge.py` (`<=200 LOC`):
  - `PCBridgeClient` (httpx + חתימת HMAC) ו-`InMemoryPCBridgeClient` לאופליין.
  - 5 כלי MCP חדשים: `pc_system_stats`, `pc_list_files`, `pc_move_or_organize_files`, `pc_launch_app`, `pc_run_powershell_alias`.
- רשום את 5 הכלים ב-`services/mcp_server_service/tools_registry_ext.py` (`29 -> 34` כלים, שמור `<=200 LOC`).
- צור `services/hitl_service/handlers_phase18.py` (`<=200 LOC`) ועדכן את `services/hitl_service/policies.yaml`:
  - `pc_file_organize` (`MEDIUM`, `ttl_seconds: 900`), `pc_app_launch` (`MEDIUM`, `ttl_seconds: 600`), `pc_powershell_run` (`CRITICAL`, `allow_auto_approve: false`, `ttl_seconds: 600`).
- כתוב `tests/test_phase18_mcp_hitl_pc.py` (`<=200 LOC`).

### שלב 18.3 — Track 3: `LocalPCOpsAgent` & Telegram `/pc` Commands
- צור `services/ops_agent_service/agents_pc_ops.py` (`<=200 LOC`, סוכן #34) עם עטיפת `<untrusted_data>` לכל פלט מה-Bridge דרך `guardrails.py`, וחווט ל-`domain_router.py` (`<=200 LOC`, מילות מפתח HE/EN).
- צור `services/notification_service/services/pc_commands.py` (`<=200 LOC`) וחווט ל-`command_router.py`:
  - `/pc status`, `/pc apps`, ו-`/pc stop` (Kill Switch המאומת ב-`admin` RBAC + פרסום `pc.bridge.killed`).
- כתוב `tests/test_phase18_agent_telegram_pc.py` (`<=200 LOC`).

### שלב 18.4 — Config, Postman 18, Evals (`96/96`) & Full Verification
- עדכן `.env.example`, `docker-compose.yml` (`extra_hosts: ["host.docker.internal:host-gateway"]` + `PC_BRIDGE_URL`), `infra/k8s/base/configmap.yaml` ו-`infra/k8s/base/secret.example.yaml` (`PC_BRIDGE_SECRET`).
- צור תיקייה `18 - Local PC Ops Bridge (Phase 18)` ב-Postman (`5` בקשות).
- הוסף `6` תרחישי Evals חדשים ל-`evals/datasets/` (סה"כ **`96/96`** ב-`--strict`).
- עדכן סימוני `[x]` ב-`docs/PLAN.md` וב-`docs/STATE.md` רק לאחר שכל שערי האימות עוברים.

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
- פלט אימות של כל 8 הפקודות למעלה (`0` שגיאות, **`96/96` Evals**, `0` שינויים ב-`app/`).
