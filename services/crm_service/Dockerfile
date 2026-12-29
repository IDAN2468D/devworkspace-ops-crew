FROM python:3.12-slim

WORKDIR /app

COPY services/crm_service/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY shared ./shared
COPY services/__init__.py ./services/__init__.py
COPY services/crm_service ./services/crm_service

EXPOSE 8015

CMD ["uvicorn", "services.crm_service.main:app", "--host", "0.0.0.0", "--port", "8015"]
