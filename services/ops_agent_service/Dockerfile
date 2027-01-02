FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl gnupg ca-certificates build-essential \
    && curl -fsSL https://deb.nodesource.com/setup_20.x | bash - \
    && apt-get install -y --no-install-recommends nodejs \
    && npm install -g \
       @openbnb/mcp-server-airbnb \
       @notionhq/notion-mcp-server \
       @modelcontextprotocol/server-slack \
       @abhiz123/todoist-mcp-server \
       @modelcontextprotocol/server-postgres \
    && rm -rf /var/lib/apt/lists/*

RUN npm install -g figma-developer-mcp
WORKDIR /app
COPY services/ops_agent_service/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY shared ./shared
COPY services/__init__.py ./services/__init__.py
COPY services/mcp_server_service/__init__.py services/mcp_server_service/config.py services/mcp_server_service/mcp_firewall.py services/mcp_server_service/tools_pc_bridge.py services/mcp_server_service/tools_browser_use.py services/mcp_server_service/k8s_cluster_client.py services/mcp_server_service/mcp_broker_guard.py services/mcp_server_service/mcp_broker_client.py services/mcp_server_service/tools_mcp_broker.py services/mcp_server_service/il_bills_parser.py services/mcp_server_service/il_bills_analyzer.py services/mcp_server_service/tools_il_bills.py services/mcp_server_service/brain_ingest_guard.py services/mcp_server_service/brain_graph_store.py services/mcp_server_service/tools_second_brain.py services/mcp_server_service/slo_evidence_guard.py services/mcp_server_service/slo_engine.py services/mcp_server_service/slo_store.py services/mcp_server_service/tools_slo_ops.py services/mcp_server_service/oref_readiness_store.py services/mcp_server_service/oref_intel_engine.py services/mcp_server_service/tools_oref_policy.py services/mcp_server_service/tools_oref_readiness.py services/mcp_server_service/tools_oref_intel.py services/mcp_server_service/tools_oref_family.py services/mcp_server_service/tools_oref_continuity.py services/mcp_server_service/tools_oref_v5.py ./services/mcp_server_service/
COPY services/israel_lifeops_service/__init__.py services/israel_lifeops_service/config.py services/israel_lifeops_service/shelters_il.py ./services/israel_lifeops_service/
COPY services/oref_alerts_service/__init__.py services/oref_alerts_service/storage_ro.py ./services/oref_alerts_service/
COPY services/crm_service ./services/crm_service
COPY services/audit_service/__init__.py services/audit_service/ledger_signer.py ./services/audit_service/
COPY services/local_pc_bridge ./services/local_pc_bridge
COPY services/ops_agent_service ./services/ops_agent_service

RUN mkdir -p /app/secrets
EXPOSE 8004
CMD ["uvicorn", "services.ops_agent_service.main:app", "--host", "0.0.0.0", "--port", "8004"]
