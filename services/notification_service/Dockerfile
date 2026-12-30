FROM python:3.12-slim

WORKDIR /app
COPY services/notification_service/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY shared ./shared
COPY shared/schemas_deals_il.py ./shared/schemas_deals_il.py
COPY shared/schemas_deals_v2.py ./shared/schemas_deals_v2.py
COPY evals/__init__.py ./evals/__init__.py
COPY evals/owasp_agentic_2026.py ./evals/owasp_agentic_2026.py
COPY services/__init__.py ./services/__init__.py
COPY services/ops_agent_service/__init__.py ./services/ops_agent_service/__init__.py
COPY services/ops_agent_service/guardrails.py ./services/ops_agent_service/guardrails.py
COPY services/ops_agent_service/skill_scanner.py ./services/ops_agent_service/skill_scanner.py
COPY services/ops_agent_service/shadow_router.py ./services/ops_agent_service/shadow_router.py
COPY services/ops_agent_service/mcp_connectors_phase28.py ./services/ops_agent_service/mcp_connectors_phase28.py
COPY services/ops_agent_service/notebooklm_v2_connector.py ./services/ops_agent_service/notebooklm_v2_connector.py
COPY services/ops_agent_service/contract_analyzer.py ./services/ops_agent_service/contract_analyzer.py
COPY services/ops_agent_service/career_coach.py ./services/ops_agent_service/career_coach.py
COPY services/ops_agent_service/subscription_hunter.py ./services/ops_agent_service/subscription_hunter.py
COPY services/ops_agent_service/meeting_autopilot.py ./services/ops_agent_service/meeting_autopilot.py
COPY services/ops_agent_service/pc_autopilot_planner.py ./services/ops_agent_service/pc_autopilot_planner.py
COPY services/mcp_server_service/__init__.py ./services/mcp_server_service/__init__.py
COPY services/mcp_server_service/config.py ./services/mcp_server_service/config.py
COPY services/mcp_server_service/mcp_firewall.py ./services/mcp_server_service/mcp_firewall.py
COPY services/mcp_server_service/tools_pc_bridge.py ./services/mcp_server_service/tools_pc_bridge.py
COPY services/mcp_server_service/tools_openspec_drift.py ./services/mcp_server_service/tools_openspec_drift.py
COPY services/mcp_server_service/tools_notebooklm.py ./services/mcp_server_service/tools_notebooklm.py
COPY services/mcp_server_service/tools_notebooklm_v2.py ./services/mcp_server_service/tools_notebooklm_v2.py
COPY services/mcp_server_service/tools_exa_scout.py ./services/mcp_server_service/tools_exa_scout.py
COPY services/mcp_server_service/tools_calcom.py ./services/mcp_server_service/tools_calcom.py
COPY services/mcp_server_service/tools_saas_tenant.py ./services/mcp_server_service/tools_saas_tenant.py
COPY services/mcp_server_service/tools_subscriptions.py ./services/mcp_server_service/tools_subscriptions.py
COPY services/mcp_server_service/tools_travel_tlv.py ./services/mcp_server_service/tools_travel_tlv.py
COPY services/mcp_server_service/tools_billing.py ./services/mcp_server_service/tools_billing.py
COPY services/mcp_server_service/tools_vehicle_ops.py ./services/mcp_server_service/tools_vehicle_ops.py
COPY services/mcp_server_service/tools_meeting_autopilot.py ./services/mcp_server_service/tools_meeting_autopilot.py
COPY services/mcp_server_service/tools_pc_autopilot.py ./services/mcp_server_service/tools_pc_autopilot.py
COPY services/mcp_server_service/tools_browser_use.py ./services/mcp_server_service/tools_browser_use.py
COPY services/mcp_server_service/k8s_cluster_client.py ./services/mcp_server_service/k8s_cluster_client.py
COPY services/mcp_server_service/tools_k8s_ops.py ./services/mcp_server_service/tools_k8s_ops.py
COPY services/mcp_server_service/tools_crm.py ./services/mcp_server_service/tools_crm.py
COPY services/mcp_server_service/mcp_broker_guard.py ./services/mcp_server_service/mcp_broker_guard.py
COPY services/mcp_server_service/mcp_broker_client.py ./services/mcp_server_service/mcp_broker_client.py
COPY services/mcp_server_service/tools_mcp_broker.py ./services/mcp_server_service/tools_mcp_broker.py
COPY services/mcp_server_service/il_bills_parser.py ./services/mcp_server_service/il_bills_parser.py
COPY services/mcp_server_service/il_bills_analyzer.py ./services/mcp_server_service/il_bills_analyzer.py
COPY services/mcp_server_service/tools_il_bills.py ./services/mcp_server_service/tools_il_bills.py
COPY services/mcp_server_service/brain_ingest_guard.py ./services/mcp_server_service/brain_ingest_guard.py
COPY services/mcp_server_service/brain_graph_store.py ./services/mcp_server_service/brain_graph_store.py
COPY services/mcp_server_service/tools_second_brain.py ./services/mcp_server_service/tools_second_brain.py
COPY services/auth_service/__init__.py ./services/auth_service/__init__.py
COPY services/auth_service/config.py ./services/auth_service/config.py
COPY services/auth_service/db.py ./services/auth_service/db.py
COPY services/auth_service/tenant_models.py ./services/auth_service/tenant_models.py
COPY services/auth_service/vault_crypto.py ./services/auth_service/vault_crypto.py
COPY services/local_pc_bridge ./services/local_pc_bridge
COPY services/document_ingestion_service ./services/document_ingestion_service
COPY services/memory_consolidation_service ./services/memory_consolidation_service
COPY services/israel_lifeops_service ./services/israel_lifeops_service
COPY services/israel_lifeops_service/deals_live_scraper.py /app/services/israel_lifeops_service/deals_live_scraper.py
COPY services/billing_service ./services/billing_service
COPY services/crm_service ./services/crm_service
COPY services/scheduler_service/__init__.py ./services/scheduler_service/__init__.py
COPY services/scheduler_service/pr_drift_reviewer.py ./services/scheduler_service/pr_drift_reviewer.py
COPY services/scheduler_service/pr_drift_autofix.py ./services/scheduler_service/pr_drift_autofix.py
COPY services/scheduler_service/pc_health_watchdog.py ./services/scheduler_service/pc_health_watchdog.py
COPY services/audit_service/__init__.py ./services/audit_service/__init__.py
COPY services/audit_service/ledger_signer.py ./services/audit_service/ledger_signer.py
COPY services/audit_service/online_trace_eval.py ./services/audit_service/online_trace_eval.py
COPY services/notification_service ./services/notification_service
COPY services/notification_service/services/deals_commands.py ./services/notification_service/services/deals_commands.py
COPY services/notification_service/services/deals_ui.py ./services/notification_service/services/deals_ui.py
COPY services/notification_service/services/deals_v2_ui.py ./services/notification_service/services/deals_v2_ui.py
COPY services/notification_service/services/deals_v2_commands.py ./services/notification_service/services/deals_v2_commands.py
COPY services/notification_service/services/il_bills_commands.py ./services/notification_service/services/il_bills_commands.py
COPY services/notification_service/services/brain_commands.py ./services/notification_service/services/brain_commands.py

EXPOSE 8007
CMD ["uvicorn", "services.notification_service.main:app", "--host", "0.0.0.0", "--port", "8007"]
