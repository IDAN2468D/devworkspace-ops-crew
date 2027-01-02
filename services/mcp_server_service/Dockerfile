FROM python:3.12-slim

WORKDIR /app

COPY services/mcp_server_service/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY shared ./shared
COPY evals ./evals
COPY services/__init__.py ./services/__init__.py
COPY services/ops_agent_service/__init__.py ./services/ops_agent_service/__init__.py
COPY services/ops_agent_service/context_manager.py ./services/ops_agent_service/context_manager.py
COPY services/ops_agent_service/guardrails.py ./services/ops_agent_service/guardrails.py
COPY services/ops_agent_service/config.py ./services/ops_agent_service/config.py
COPY services/ops_agent_service/mcp_connectors_finance.py ./services/ops_agent_service/mcp_connectors_finance.py
COPY services/ops_agent_service/mcp_connectors_phase28.py ./services/ops_agent_service/mcp_connectors_phase28.py
COPY services/ops_agent_service/notebooklm_v2_connector.py ./services/ops_agent_service/notebooklm_v2_connector.py
COPY services/ops_agent_service/kg_store.py ./services/ops_agent_service/kg_store.py
COPY services/ops_agent_service/knowledge_graph.py ./services/ops_agent_service/knowledge_graph.py
COPY services/ops_agent_service/playbook_compiler.py ./services/ops_agent_service/playbook_compiler.py
COPY services/ops_agent_service/service_catalog.py ./services/ops_agent_service/service_catalog.py
COPY services/ops_agent_service/agents_vision_debug.py ./services/ops_agent_service/agents_vision_debug.py
COPY services/ops_agent_service/loop_guard.py ./services/ops_agent_service/loop_guard.py
COPY services/ops_agent_service/contract_analyzer.py ./services/ops_agent_service/contract_analyzer.py
COPY services/ops_agent_service/career_coach.py ./services/ops_agent_service/career_coach.py
COPY services/ops_agent_service/subscription_hunter.py ./services/ops_agent_service/subscription_hunter.py
COPY services/ops_agent_service/meeting_autopilot.py ./services/ops_agent_service/meeting_autopilot.py
COPY services/ops_agent_service/pc_autopilot_planner.py ./services/ops_agent_service/pc_autopilot_planner.py
COPY services/api_gateway ./services/api_gateway
COPY services/local_pc_bridge ./services/local_pc_bridge
COPY services/scheduler_service/__init__.py ./services/scheduler_service/__init__.py
COPY services/scheduler_service/pr_drift_reviewer.py ./services/scheduler_service/pr_drift_reviewer.py
COPY services/scheduler_service/pr_drift_autofix.py ./services/scheduler_service/pr_drift_autofix.py
COPY services/scheduler_service/pc_health_watchdog.py ./services/scheduler_service/pc_health_watchdog.py
COPY services/notification_service ./services/notification_service
COPY services/voice_agent/__init__.py ./services/voice_agent/__init__.py
COPY services/voice_agent/config.py ./services/voice_agent/config.py
COPY services/voice_agent/schemas.py ./services/voice_agent/schemas.py
COPY services/voice_agent/tools_handsfree.py ./services/voice_agent/tools_handsfree.py
COPY services/document_ingestion_service ./services/document_ingestion_service
COPY services/memory_consolidation_service ./services/memory_consolidation_service
COPY services/israel_lifeops_service ./services/israel_lifeops_service
COPY services/oref_alerts_service/__init__.py services/oref_alerts_service/storage_ro.py services/oref_alerts_service/v3_corridor.py ./services/oref_alerts_service/
COPY services/billing_service ./services/billing_service
COPY services/crm_service ./services/crm_service
COPY services/israel_lifeops_service/deals_live_scraper.py ./services/israel_lifeops_service/deals_live_scraper.py
COPY services/israel_lifeops_service/deals_history.py ./services/israel_lifeops_service/deals_history.py
COPY services/israel_lifeops_service/deals_intelligence.py ./services/israel_lifeops_service/deals_intelligence.py
COPY services/auth_service/__init__.py ./services/auth_service/__init__.py
COPY services/auth_service/config.py ./services/auth_service/config.py
COPY services/auth_service/db.py ./services/auth_service/db.py
COPY services/auth_service/tenant_models.py ./services/auth_service/tenant_models.py
COPY services/auth_service/vault_crypto.py ./services/auth_service/vault_crypto.py
COPY services/audit_service/__init__.py ./services/audit_service/__init__.py
COPY services/audit_service/ledger_signer.py ./services/audit_service/ledger_signer.py
COPY services/oref_alerts_service/__init__.py services/oref_alerts_service/v3_corridor.py ./services/oref_alerts_service/
COPY services/mcp_server_service ./services/mcp_server_service

RUN mkdir -p /app/data

EXPOSE 8008

CMD ["uvicorn", "services.mcp_server_service.server:app", "--host", "0.0.0.0", "--port", "8008"]
