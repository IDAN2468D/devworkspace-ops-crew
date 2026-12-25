FROM python:3.12-slim

WORKDIR /app
ENV PYTHONPATH=/app
COPY services/scheduler_service/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY shared ./shared
COPY shared/schemas_deals_il.py ./shared/schemas_deals_il.py
COPY shared/schemas_deals_v2.py ./shared/schemas_deals_v2.py
COPY services/__init__.py ./services/__init__.py
COPY services/mcp_server_service/__init__.py ./services/mcp_server_service/__init__.py
COPY services/mcp_server_service/config.py ./services/mcp_server_service/config.py
COPY services/mcp_server_service/tools_security.py ./services/mcp_server_service/tools_security.py
COPY services/mcp_server_service/tools_sre.py ./services/mcp_server_service/tools_sre.py
COPY services/mcp_server_service/tools_openspec_drift.py ./services/mcp_server_service/tools_openspec_drift.py
COPY services/mcp_server_service/weather_client.py ./services/mcp_server_service/weather_client.py
COPY services/scheduler_service ./services/scheduler_service
COPY services/scheduler_service/deals_watch_job.py ./services/scheduler_service/deals_watch_job.py
COPY services/scheduler_service/deals_hot_job.py ./services/scheduler_service/deals_hot_job.py

RUN mkdir -p /app/data
EXPOSE 8006
CMD ["sh", "-c", "alembic -c services/scheduler_service/alembic.ini upgrade head && exec uvicorn services.scheduler_service.main:app --host 0.0.0.0 --port 8006"]
