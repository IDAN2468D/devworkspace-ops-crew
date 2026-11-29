FROM python:3.12-slim

WORKDIR /app

COPY services/mcp_server_service/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY shared ./shared
COPY services/__init__.py ./services/__init__.py
COPY services/mcp_server_service ./services/mcp_server_service

RUN mkdir -p /app/data

EXPOSE 8008

CMD ["uvicorn", "services.mcp_server_service.server:app", "--host", "0.0.0.0", "--port", "8008"]
