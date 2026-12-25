FROM python:3.12-slim

WORKDIR /app

COPY services/billing_service/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY shared ./shared
COPY services/__init__.py ./services/__init__.py
COPY services/billing_service ./services/billing_service

EXPOSE 8014

CMD ["uvicorn", "services.billing_service.main:app", "--host", "0.0.0.0", "--port", "8014"]
