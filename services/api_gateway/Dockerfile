FROM python:3.12-slim

WORKDIR /app
COPY services/api_gateway/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY shared ./shared
COPY services/__init__.py ./services/__init__.py
COPY services/api_gateway ./services/api_gateway
COPY services/notification_service ./services/notification_service
COPY services/voice_agent/__init__.py ./services/voice_agent/__init__.py
COPY services/voice_agent/tools_handsfree.py ./services/voice_agent/tools_handsfree.py
COPY services/document_ingestion_service ./services/document_ingestion_service
COPY services/memory_consolidation_service ./services/memory_consolidation_service
COPY services/mcp_server_service ./services/mcp_server_service
COPY services/oref_alerts_service/__init__.py services/oref_alerts_service/v3_corridor.py ./services/oref_alerts_service/
COPY services/local_pc_bridge ./services/local_pc_bridge
COPY services/scheduler_service/__init__.py ./services/scheduler_service/__init__.py
COPY services/scheduler_service/pr_drift_reviewer.py ./services/scheduler_service/pr_drift_reviewer.py
COPY services/scheduler_service/pr_drift_autofix.py ./services/scheduler_service/pr_drift_autofix.py
COPY services/scheduler_service/pc_health_watchdog.py ./services/scheduler_service/pc_health_watchdog.py
COPY services/ops_agent_service/__init__.py ./services/ops_agent_service/__init__.py
COPY services/ops_agent_service/guardrails.py ./services/ops_agent_service/guardrails.py

EXPOSE 8000
CMD ["uvicorn", "services.api_gateway.main:app", "--host", "0.0.0.0", "--port", "8000"]
