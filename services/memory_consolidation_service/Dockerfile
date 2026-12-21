FROM python:3.12-slim

WORKDIR /app

COPY services/memory_consolidation_service/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY shared ./shared
COPY services/__init__.py ./services/__init__.py
COPY services/memory_consolidation_service ./services/memory_consolidation_service

EXPOSE 8012

CMD ["uvicorn", "services.memory_consolidation_service.main:app", "--host", "0.0.0.0", "--port", "8012"]
