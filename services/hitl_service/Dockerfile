FROM python:3.12-slim

WORKDIR /app
ENV PYTHONPATH=/app
COPY services/hitl_service/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY shared ./shared
COPY services/__init__.py ./services/__init__.py
COPY services/local_pc_bridge ./services/local_pc_bridge
COPY services/audit_service/__init__.py ./services/audit_service/__init__.py
COPY services/audit_service/ledger_signer.py ./services/audit_service/ledger_signer.py
COPY services/mcp_server_service/__init__.py ./services/mcp_server_service/__init__.py
COPY services/mcp_server_service/k8s_cluster_client.py ./services/mcp_server_service/k8s_cluster_client.py
COPY services/mcp_server_service/mcp_broker_guard.py ./services/mcp_server_service/mcp_broker_guard.py
COPY services/mcp_server_service/mcp_broker_client.py ./services/mcp_server_service/mcp_broker_client.py
COPY services/mcp_server_service/tools_mcp_broker.py ./services/mcp_server_service/tools_mcp_broker.py
COPY services/hitl_service ./services/hitl_service

RUN mkdir -p /app/data
EXPOSE 8002
CMD ["sh", "-c", "alembic -c services/hitl_service/alembic.ini upgrade head && exec uvicorn services.hitl_service.main:app --host 0.0.0.0 --port 8002"]
