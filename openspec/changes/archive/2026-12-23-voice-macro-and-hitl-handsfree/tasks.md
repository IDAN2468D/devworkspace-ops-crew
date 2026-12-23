# Tasks — `voice-macro-and-hitl-handsfree`

- [x] 1.1 צור `shared/schemas_voice_handsfree.py` (`<= 85 LOC`), הוסף `TOPIC_VOICE_HANDSFREE_EXECUTED` ל-`shared/events_topics.py` ו-`voice_dispatch_macro` ל-`shared/rbac_matrix.py`.
  - Verification: `cmd /c uvx ruff check shared/`
- [x] 1.2 צור `services/voice_agent/tools_handsfree.py` (`<= 160 LOC`) וחווט ב-`services/voice_agent/tools.py` (`<= 200 LOC`).
  - Verification: `cmd /c python scripts/check_line_limits.py`
- [x] 1.3 צור `services/mcp_server_service/tools_voice_handsfree.py` (`<= 100 LOC`), צור `tools_registry_phase26.py` ושרשר ב-`tools_registry_phase25.py`.
  - Verification: `cmd /c uvx ruff check services/mcp_server_service/`
- [x] 1.4 צור `tests/test_voice_macro_hitl_handsfree.py` (`<= 180 LOC`), עדכן בדיקות ספירת `TOOL_REGISTRY`, והרץ `openspec validate --all --strict`, `ruff`, `pytest`, `evals`.
  - Verification: `cmd /c uv run --with-requirements requirements.txt pytest tests/test_voice_macro_hitl_handsfree.py -v`
- [x] 1.5 ארכב את `voice-macro-and-hitl-handsfree` ועדכן שורת סיכום ב-`docs/STATE.md`.
