"""Phase 8 tests: Creative (Canva), Sales (HubSpot/Airtable), WorkflowBridge (Zapier/Make) & Lifestyle MCPs."""

from __future__ import annotations

from services.ops_agent_service.agents_creative_sales import (
    CreativeAndBrandStudioAgent,
    SalesAndPipelineAgent,
    WorkflowBridgeAgent,
)
from services.ops_agent_service.mcp_connectors_lifestyle import (
    LIFESTYLE_ALLOWLISTS,
    ZAPIER_READ_TOOLS,
    read_zapier_actions_mock,
)


def test_lifestyle_mcp_allowlists_are_strictly_read_only():
    assert len(LIFESTYLE_ALLOWLISTS) == 9
    assert "trigger_action" not in ZAPIER_READ_TOOLS
    for server, tools in LIFESTYLE_ALLOWLISTS.items():
        assert len(tools) >= 2, f"{server} allowlist should not be empty"
        for tool in tools:
            assert not any(verb in tool.lower() for verb in ("delete", "create", "trigger", "refund", "cancel"))


def test_creative_and_brand_studio_agent_queues_hitl():
    agent = CreativeAndBrandStudioAgent()
    export_res = agent.propose_export("cnv_01", export_format="pptx")
    assert export_res["format"] == "pptx"
    assert export_res["hitl"]["action_type"] == "canva_export_design"

    edit_res = agent.propose_edit("cnv_01", "Update Q4 revenue slide")
    assert edit_res["hitl"]["action_type"] == "canva_design_edit"


def test_sales_and_pipeline_agent_flags_deals_without_next_step():
    agent = SalesAndPipelineAgent()
    followups, hitl_actions = agent.find_stalled_deals()
    assert len(followups) >= 1
    assert followups[0].source_system == "hubspot"
    assert hitl_actions[0]["action_type"] == "hubspot_task_create"


def test_workflow_bridge_agent_wraps_untrusted_and_blocks_direct_zapier_exec():
    raw_actions = read_zapier_actions_mock("invoice")
    assert '<untrusted_data source="zapier">' in raw_actions

    agent = WorkflowBridgeAgent()
    res = agent.propose_zap_trigger("zap_01", "Create ERP Invoice", {"amount": 500})
    assert res["executed_directly"] is False
    assert res["requires_hitl"] is True
    assert res["risk_level"] == "HIGH"
    assert res["allow_auto_approve"] is False
    assert '<untrusted_data source="zapier">' in res["preview"]
    assert res["hitl"]["action_type"] == "zapier_trigger_action"
