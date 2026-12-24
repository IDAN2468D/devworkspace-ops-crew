# Tasks — `israel-lifeops-smart-bills-and-gov-radar`

- [x] 1.1 צור `shared/schemas_israel_bills.py` (`<= 95 LOC`), הוסף `TOPIC_IL_BILL_ANOMALY_DETECTED` ו-`TOPIC_IL_RENEWAL_ALERT` ל-`shared/events_topics.py`, ורשום `israel_lifeops_radar` ב-`shared/rbac_matrix.py`.
  - Verification: `cmd /c uvx ruff check shared/`
- [x] 1.2 צור `services/israel_lifeops_service/bills_radar.py` (`<= 175 LOC`) הכולל `bill_sha256` idempotency, זיהוי חריגות `>25%` מול ממוצע 3 תקופות, סיווג דחיפות חידושים, מיסוך PII ויצירת טיוטת פנייה בעברית (`hitl_required=True`, `sent=False`).
  - Verification: `cmd /c uvx ruff check services/israel_lifeops_service/`
- [x] 1.3 חווט `POST /api/v1/il/bills/ingest`, `GET /api/v1/il/bills/radar` ו-`POST /api/v1/il/bills/draft-dispute` ב-`services/israel_lifeops_service/main.py` (`<= 160 LOC`).
  - Verification: `cmd /c python scripts/check_line_limits.py`
- [x] 1.4 צור `services/notification_service/services/bills_commands.py` (`<= 115 LOC`) וחווט את פקודת `/bills` ב-`command_router.py` (`<= 200 LOC`).
  - Verification: `cmd /c uvx ruff check services/notification_service/`
- [x] 1.5 צור `services/mcp_server_service/tools_israel_bills_radar.py` (`<= 115 LOC`), `services/mcp_server_service/tools_registry_phase27.py` (`<= 85 LOC`), וחבר ל-`tools_registry.py` (סה"כ 65 כלי MCP).
  - Verification: `cmd /c uvx ruff check services/mcp_server_service/`
- [x] 1.6 צור `tests/test_israel_bills_radar.py` (`<= 185 LOC`), עדכן ספירת `TOOL_REGISTRY` בבדיקות הקיימות במידת הצורך, והוסף תרחיש Eval דטרמיניסטי עבור `israel_lifeops_radar`.
  - Verification: `cmd /c uv run --with-requirements requirements.txt pytest tests/test_israel_bills_radar.py -v`
- [x] 1.7 הרץ שער אימות מלא: `ruff`, `pytest`, `evals --mode deterministic --strict`, `scripts/check_line_limits.py`, `openspec validate --all --strict`, `docker compose config -q`.
  - Verification: `cmd /c uv run --with-requirements requirements.txt python -m evals.runner --mode deterministic --strict`
- [x] 1.8 ארכב את `israel-lifeops-smart-bills-and-gov-radar` ל-`openspec/specs/`, עדכן שורת סיכום ב-`docs/STATE.md`, ובצע PR מענף `feat/phase27-israel-bills-radar` אל `main`.
  - Verification: `cmd /c openspec validate --all --strict`
