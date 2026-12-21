FROM python:3.12-slim

WORKDIR /app

COPY services/document_ingestion_service/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY shared ./shared
COPY services/__init__.py ./services/__init__.py
COPY services/document_ingestion_service ./services/document_ingestion_service

EXPOSE 8011

CMD ["uvicorn", "services.document_ingestion_service.main:app", "--host", "0.0.0.0", "--port", "8011"]
