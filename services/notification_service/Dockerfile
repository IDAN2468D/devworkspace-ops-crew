FROM python:3.12-slim

WORKDIR /app
COPY services/notification_service/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY shared ./shared
COPY evals/__init__.py evals/owasp_agentic_2026.py ./evals/
COPY services/__init__.py ./services/
COPY services/ops_agent_service/__init__.py \
    services/ops_agent_service/guardrails.py \
    services/ops_agent_service/skill_scanner.py \
    services/ops_agent_service/shadow_router.py \
    services/ops_agent_service/mcp_connectors_phase28.py \
    services/ops_agent_service/notebooklm_v2_connector.py \
    services/ops_agent_service/contract_analyzer.py \
    services/ops_agent_service/career_coach.py \
    services/ops_agent_service/subscription_hunter.py \
    services/ops_agent_service/meeting_autopilot.py \
    services/ops_agent_service/pc_autopilot_planner.py \
    ./services/ops_agent_service/
COPY services/mcp_server_service/__init__.py \
    services/mcp_server_service/config.py \
    services/mcp_server_service/mcp_firewall.py \
    services/mcp_server_service/tools_pc_bridge.py \
    services/mcp_server_service/tools_openspec_drift.py \
    services/mcp_server_service/tools_notebooklm.py \
    services/mcp_server_service/tools_notebooklm_v2.py \
    services/mcp_server_service/tools_exa_scout.py \
    services/mcp_server_service/tools_calcom.py \
    services/mcp_server_service/tools_saas_tenant.py \
    services/mcp_server_service/tools_subscriptions.py \
    services/mcp_server_service/tools_travel_tlv.py \
    services/mcp_server_service/tools_billing.py \
    services/mcp_server_service/tools_vehicle_ops.py \
    services/mcp_server_service/tools_meeting_autopilot.py \
    services/mcp_server_service/tools_pc_autopilot.py \
    services/mcp_server_service/tools_browser_use.py \
    services/mcp_server_service/k8s_cluster_client.py \
    services/mcp_server_service/tools_k8s_ops.py \
    services/mcp_server_service/tools_crm.py \
    services/mcp_server_service/mcp_broker_guard.py \
    services/mcp_server_service/mcp_broker_client.py \
    services/mcp_server_service/tools_mcp_broker.py \
    services/mcp_server_service/il_bills_parser.py \
    services/mcp_server_service/il_bills_analyzer.py \
    services/mcp_server_service/tools_il_bills.py \
    services/mcp_server_service/brain_ingest_guard.py \
    services/mcp_server_service/brain_graph_store.py \
    services/mcp_server_service/tools_second_brain.py \
    services/mcp_server_service/slo_evidence_guard.py \
    services/mcp_server_service/slo_engine.py \
    services/mcp_server_service/slo_store.py \
    services/mcp_server_service/tools_slo_ops.py \
    services/mcp_server_service/oref_readiness_store.py \
    services/mcp_server_service/oref_intel_engine.py \
    services/mcp_server_service/tools_oref_policy.py \
    services/mcp_server_service/tools_oref_readiness.py \
    services/mcp_server_service/tools_oref_intel.py \
    services/mcp_server_service/tools_oref_family.py \
    services/mcp_server_service/tools_oref_continuity.py \
    ./services/mcp_server_service/
COPY services/auth_service/__init__.py \
    services/auth_service/config.py \
    services/auth_service/db.py \
    services/auth_service/tenant_models.py \
    services/auth_service/vault_crypto.py \
    ./services/auth_service/
COPY services/local_pc_bridge ./services/local_pc_bridge
COPY services/document_ingestion_service ./services/document_ingestion_service
COPY services/memory_consolidation_service ./services/memory_consolidation_service
COPY services/israel_lifeops_service ./services/israel_lifeops_service
COPY services/oref_alerts_service/__init__.py services/oref_alerts_service/storage_ro.py ./services/oref_alerts_service/
COPY services/billing_service ./services/billing_service
COPY services/crm_service ./services/crm_service
COPY services/scheduler_service/__init__.py \
    services/scheduler_service/pr_drift_reviewer.py \
    services/scheduler_service/pr_drift_autofix.py \
    services/scheduler_service/pc_health_watchdog.py \
    ./services/scheduler_service/
COPY services/audit_service/__init__.py \
    services/audit_service/ledger_signer.py \
    services/audit_service/online_trace_eval.py \
    ./services/audit_service/
COPY services/notification_service ./services/notification_service

EXPOSE 8007
CMD ["uvicorn", "services.notification_service.main:app", "--host", "0.0.0.0", "--port", "8007"]
