"""Unit tests for Phase 10.3: Playbook Compiler & Runner, Service Catalog & MCP Tools, Voice Summarizer."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from services.mcp_server_service.tools_catalog import (
    CATALOG_TOOL_SPECS,
    compile_playbook,
    get_blast_radius,
    get_service_scorecard,
)
from services.notification_service.voice_summarizer import (
    clean_text_for_speech,
    extract_followup_buttons,
    summarize_for_hebrew_voice,
)
from services.ops_agent_service.knowledge_graph import BiTemporalKnowledgeGraph
from services.ops_agent_service.playbook_compiler import (
    PlaybookDAG,
    PlaybookStep,
    PlaybookValidationError,
    build_playbook_hitl_payload,
    compile_nl_to_playbook,
    export_playbook,
    validate_playbook_dag,
)
from services.ops_agent_service.service_catalog import (
    MICROSERVICES,
    ServiceCatalog,
    compute_scorecard,
    suggest_remediation,
)
from services.scheduler_service.playbook_runner import (
    PLAYBOOK_EXECUTED_TOPIC,
    InMemoryPlaybookStore,
    PlaybookRunner,
    PostgresPlaybookStore,
)


class TestPlaybookCompiler:
    def test_compile_hebrew_nl_with_cron_and_hitl(self) -> None:
        dag = compile_nl_to_playbook(
            "כל בוקר ב-8 סרוק התראה ב-Prometheus ואז פתח PR תיקון ושלח סיכום בטלגרם",
            tenant_id="tenant-il",
        )
        assert dag.tenant_id == "tenant-il"
        assert dag.trigger_cron == "0 8 * * *"
        assert len(dag.steps) == 2
        assert dag.steps[0].agent_name == "IncidentSREAgent"
        assert dag.steps[0].requires_hitl is False
        assert dag.steps[1].requires_hitl is True

    def test_compile_english_nl_with_topic_and_failure_policy(self) -> None:
        dag = compile_nl_to_playbook(
            "On CI failure run pytest retry then deploy service and abort on fail",
            tenant_id="tenant-en",
        )
        assert dag.trigger_topic == "github.workflow.failed"
        assert len(dag.steps) == 2
        assert dag.steps[0].agent_name == "CIHealerAgent"
        assert dag.steps[0].on_failure == "retry"
        assert dag.steps[1].requires_hitl is True
        assert dag.steps[1].on_failure == "abort"

    def test_validation_rejects_duplicates_and_cycles(self) -> None:
        dup_dag = PlaybookDAG(
            playbook_id="pb_dup",
            tenant_id="t1",
            name="Dup",
            steps=[
                PlaybookStep(step_id="s1", agent_name="OpsSupervisor", instruction="a"),
                PlaybookStep(step_id="s1", agent_name="OpsSupervisor", instruction="b"),
            ],
        )
        with pytest.raises(PlaybookValidationError, match="Duplicate step_id"):
            validate_playbook_dag(dup_dag)

        cyclic_dag = PlaybookDAG(
            playbook_id="pb_cyc",
            tenant_id="t1",
            name="Cyclic",
            steps=[
                PlaybookStep(step_id="s1", agent_name="OpsSupervisor", instruction="a"),
                PlaybookStep(step_id="s2", agent_name="OpsSupervisor", instruction="b"),
            ],
        )
        with pytest.raises(PlaybookValidationError, match="Cycle detected"):
            validate_playbook_dag(cyclic_dag, dependencies={"s1": ["s2"], "s2": ["s1"]})

        bad_cron = PlaybookDAG(
            playbook_id="pb_cron",
            tenant_id="t1",
            name="BadCron",
            trigger_cron="0 8 *",
            steps=[PlaybookStep(step_id="s1", agent_name="OpsSupervisor", instruction="a")],
        )
        with pytest.raises(PlaybookValidationError, match="Invalid 5-field cron"):
            validate_playbook_dag(bad_cron)

    def test_export_yaml_json_and_hitl_payload(self) -> None:
        dag = compile_nl_to_playbook("Every hour check security CVE scan", tenant_id="t1")
        as_json = json.loads(export_playbook(dag, fmt="json"))
        assert as_json["playbook_id"] == dag.playbook_id
        as_yaml = export_playbook(dag, fmt="yaml")
        assert dag.playbook_id in as_yaml

        hitl = build_playbook_hitl_payload(dag, requested_by="dev-user")
        assert hitl["action_type"] == "playbook_activate"
        assert hitl["risk_level"] == "MEDIUM"
        assert hitl["allow_auto_approve"] is False
        assert hitl["tenant_id"] == "t1"


class TestPlaybookStoreAndRunner:
    def test_inmemory_and_sql_store_tenant_isolation(self) -> None:
        dag_a = compile_nl_to_playbook("Daily check alerts", tenant_id="tenant-a", enabled=True)
        for store in (InMemoryPlaybookStore(), PostgresPlaybookStore("sqlite:///:memory:")):
            store.save(dag_a)
            assert store.get(dag_a.playbook_id, tenant_id="tenant-a") is not None
            assert store.get(dag_a.playbook_id, tenant_id="tenant-b") is None
            assert store.list_for_tenant("tenant-b") == []
            assert store.delete(dag_a.playbook_id, tenant_id="tenant-b") is False
            assert store.delete(dag_a.playbook_id, tenant_id="tenant-a") is True

    @pytest.mark.asyncio
    async def test_runner_hitl_pause_and_event_emission(self) -> None:
        events: list[tuple[str, dict[str, Any]]] = []
        dag = PlaybookDAG(
            playbook_id="pb_hitl",
            tenant_id="t1",
            name="Deploy Flow",
            steps=[
                PlaybookStep(step_id="s1", agent_name="CIHealerAgent", instruction="run tests"),
                PlaybookStep(step_id="s2", agent_name="OpsSupervisor", instruction="deploy", requires_hitl=True),
            ],
        )
        runner = PlaybookRunner(event_publisher=lambda topic, payload: events.append((topic, payload)))
        res = await runner.run(dag)
        assert res["status"] == "awaiting_hitl"
        assert res["hitl_pending_step"] == "s2"
        assert len(events) == 1 and events[0][0] == PLAYBOOK_EXECUTED_TOPIC

        res_approved = await runner.run(dag, approved_steps={"s2"})
        assert res_approved["status"] == "completed"
        assert res_approved["steps_executed"] == 2

    @pytest.mark.asyncio
    async def test_runner_on_failure_policies(self) -> None:
        attempts = {"s1": 0}

        def flaky_exec(step: PlaybookStep, _ctx: dict[str, Any]) -> dict[str, Any]:
            if step.step_id == "s1":
                attempts["s1"] += 1
                if attempts["s1"] < 2:
                    raise RuntimeError("transient error")
                return {"recovered": True}
            if step.step_id == "s_fail":
                raise RuntimeError("hard failure")
            return {"ok": True}

        runner = PlaybookRunner(step_executor=flaky_exec, max_retries=2)
        retry_dag = PlaybookDAG(
            playbook_id="pb_retry",
            tenant_id="t1",
            name="Retry",
            steps=[PlaybookStep(step_id="s1", agent_name="CIHealerAgent", instruction="retry", on_failure="retry")],
        )
        r_retry = await runner.run(retry_dag)
        assert r_retry["status"] == "completed"
        assert attempts["s1"] == 2

        abort_dag = PlaybookDAG(
            playbook_id="pb_abort",
            tenant_id="t1",
            name="Abort",
            steps=[
                PlaybookStep(step_id="s_fail", agent_name="OpsSupervisor", instruction="fail", on_failure="abort"),
                PlaybookStep(step_id="s_next", agent_name="OpsSupervisor", instruction="never"),
            ],
        )
        r_abort = await runner.run(abort_dag)
        assert r_abort["status"] == "aborted"
        assert r_abort["steps_executed"] == 1

        notify_dag = PlaybookDAG(
            playbook_id="pb_notify",
            tenant_id="t1",
            name="Notify",
            steps=[
                PlaybookStep(step_id="s_fail", agent_name="OpsSupervisor", instruction="fail", on_failure="notify"),
                PlaybookStep(step_id="s_after", agent_name="NotificationAgent", instruction="continue"),
            ],
        )
        r_notify = await runner.run(notify_dag)
        assert r_notify["status"] == "completed_with_warnings"
        assert r_notify["steps_executed"] == 2


class TestServiceCatalogAndMCPTools:
    def test_scorecard_tiers_and_remediation_on_drop(self) -> None:
        gold = compute_scorecard("api-gateway", max_file_loc=150, open_cves=0, test_pass_rate=1.0, spec_drift_count=0, dora_deploy_freq_weekly=5.0)
        silver = compute_scorecard("api-gateway", max_file_loc=240, open_cves=1, test_pass_rate=0.95, spec_drift_count=0, dora_deploy_freq_weekly=3.0)
        bronze = compute_scorecard("api-gateway", max_file_loc=260, open_cves=1, test_pass_rate=0.85, spec_drift_count=1, dora_deploy_freq_weekly=1.5)
        needs = compute_scorecard("api-gateway", max_file_loc=420, open_cves=4, test_pass_rate=0.5, spec_drift_count=3, dora_deploy_freq_weekly=0.2)

        assert gold.tier == "Gold" and gold.score >= 85
        assert silver.tier == "Silver" and 70 <= silver.score < 85
        assert bronze.tier == "Bronze" and 50 <= bronze.score < 70
        assert needs.tier == "NeedsAction" and needs.score < 50

        assert suggest_remediation(gold) is None
        rem_drop = suggest_remediation(silver, previous_tier="Gold")
        assert rem_drop is not None and rem_drop["tier_dropped"] is True

        cat = ServiceCatalog(repo_root=Path("."))
        assert len(MICROSERVICES) == 10
        scanned = cat.get_scorecard("ops-agent-service")
        assert scanned.max_file_loc > 0
        c1, r1 = cat.evaluate_with_remediation("audit-service", metrics={"max_file_loc": 140, "open_cves": 0})
        assert c1.tier == "Gold" and r1 is None
        c2, r2 = cat.evaluate_with_remediation("audit-service", metrics={"max_file_loc": 350, "open_cves": 2})
        assert c2.tier != "Gold" and r2 is not None and r2["tier_dropped"] is True

    @pytest.mark.asyncio
    async def test_catalog_mcp_tools(self) -> None:
        assert set(CATALOG_TOOL_SPECS.keys()) == {"get_service_scorecard", "get_blast_radius", "compile_playbook"}
        all_cards = await get_service_scorecard("all")
        assert all_cards["total_services"] == 10
        one_card = await get_service_scorecard("hitl-service")
        assert one_card["scorecard"]["service_name"] == "hitl-service"

        kg = BiTemporalKnowledgeGraph()
        kg.add_edge("service:a", "calls", "service:b")
        kg.add_edge("service:b", "calls", "service:c")
        kg.add_edge("service:c", "reads", "db:postgres")
        blast_d1 = await get_blast_radius("service:a", max_depth=1, graph=kg)
        assert blast_d1["impacted_entities"] == ["service:b"]
        blast_d3 = await get_blast_radius("service:a", max_depth=3, graph=kg)
        assert set(blast_d3["impacted_entities"]) == {"service:b", "service:c", "db:postgres"}

        compiled = await compile_playbook("כל בוקר ב-9 סרוק פגיעויות CVE", tenant_id="t-mcp", fmt="yaml")
        assert compiled["status"] == "success"
        assert compiled["hitl_activation"]["action_type"] == "playbook_activate"


class TestVoiceSummarizer:
    def test_strips_markdown_urls_code_and_targets_30s(self) -> None:
        long_hebrew = (
            "# סיכום תקרית SRE\n"
            "התראה קריטית זוהתה בשירות **ops-agent-service** עם 3 שגיאות ב-5 הדקות האחרונות.\n"
            "```python\nraise RuntimeError('boom')\n```\n"
            "קישור לדשבורד: https://grafana.internal/d/ops-123 [פתח ב-Grafana](https://grafana.internal).\n"
            "| Service | Status |\n| --- | --- |\n| api-gateway | OK |\n"
            + " ".join(
                f"משפט פירוט מספר {i} המתאר את מצב המערכת, בדיקות ה-CI, מדדי העומס וסטטוס אישורי ה-HITL הממתינים למפתח."
                for i in range(1, 22)
            )
        )
        cleaned = clean_text_for_speech(long_hebrew)
        assert "https://" not in cleaned
        assert "```" not in cleaned
        assert "RuntimeError" not in cleaned
        assert "**" not in cleaned

        res = summarize_for_hebrew_voice(long_hebrew, target_seconds=30)
        assert res.was_summarized is True
        assert 50 <= res.word_count <= 125
        assert res.estimated_seconds <= 40.0
        assert "https://" not in res.spoken_text
        flat_cbs = [btn["callback_data"] for row in res.inline_keyboard["inline_keyboard"] for btn in row]
        assert "voice:full_text" in flat_cbs
        assert "hitl:approve_low" in flat_cbs

    def test_short_text_preserved_and_buttons_extracted(self) -> None:
        short = "הושלם סריקת Playbook בהצלחה ונוצרו 2 המלצות חדשות."
        res = summarize_for_hebrew_voice(short, target_seconds=30)
        assert res.was_summarized is False
        assert "Playbook" in res.spoken_text
        buttons = extract_followup_buttons("נדרש אישור HITL ל-PR עם Scorecard", was_summarized=False)
        callbacks = {b["callback_data"] for row in buttons["inline_keyboard"] for b in row}
        assert "hitl:approve_low" in callbacks
        assert "catalog:summary" in callbacks


class TestPhase10Wave2CWiring:
    def test_ops_catalog_and_playbooks_endpoints(self) -> None:
        from fastapi.testclient import TestClient

        from services.ops_agent_service.main import app as ops_app

        client = TestClient(ops_app)
        resp = client.post(
            "/api/v1/playbooks/compile",
            json={"description": "כל בוקר ב-8 סרוק התראות ואז שלח סיכום בטלגרם", "fmt": "yaml"},
            headers={"X-Tenant-ID": "tenant-api", "X-User-Role": "developer"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "compiled"
        assert data["playbook"]["tenant_id"] == "tenant-api"
        assert data["hitl_activation"]["risk_level"] == "MEDIUM"

        cards = client.get("/api/v1/catalog/scorecards")
        assert cards.status_code == 200
        assert cards.json()["total_services"] == 10

        single = client.get("/api/v1/catalog/scorecards/api-gateway")
        assert single.status_code == 200
        assert single.json()["scorecard"]["service_name"] == "api-gateway"

    def test_gateway_routes_and_mcp_27_tools_registry(self) -> None:
        from types import SimpleNamespace

        from services.api_gateway.security import _resolve_upstream
        from services.mcp_server_service.tools_registry import (
            TOOL_REGISTRY,
            check_tool_role_permission,
        )
        from shared.rbac import check_permission

        gw_settings = SimpleNamespace(ops_agent_service_url="http://ops-agent-service:8004")
        assert _resolve_upstream("/api/v1/playbooks/compile", gw_settings) == "http://ops-agent-service:8004"
        assert _resolve_upstream("/api/v1/catalog/scorecards", gw_settings) == "http://ops-agent-service:8004"
        assert check_permission("viewer", "GET", "/api/v1/catalog/scorecards") is True
        assert check_permission("viewer", "POST", "/api/v1/playbooks/compile") is False
        assert check_permission("developer", "POST", "/api/v1/playbooks/compile") is True

        assert len(TOOL_REGISTRY) == 27
        assert check_tool_role_permission("viewer", "get_service_scorecard") is True
        assert check_tool_role_permission("viewer", "get_blast_radius") is True
        assert check_tool_role_permission("viewer", "compile_playbook") is False
        assert check_tool_role_permission("developer", "compile_playbook") is True

    @pytest.mark.asyncio
    async def test_voice_reply_uses_smart_summarizer(self) -> None:
        from types import SimpleNamespace

        from services.notification_service.voice_reply import send_telegram_voice_reply

        long_text = " ".join(f"התראה מספר {i} עם פירוט מלא על בדיקות CI ו-HITL." for i in range(1, 35))
        settings = SimpleNamespace(telegram_voice_reply_enabled=True, telegram_bot_token="", telegram_voice_name="he-IL-HilaNeural")
        res = await send_telegram_voice_reply("chat-1", long_text, settings, dry_run=True)
        assert res["ok"] is True
        assert res["was_summarized"] is True
        assert res["word_count"] <= 125
        assert "inline_keyboard" in res
