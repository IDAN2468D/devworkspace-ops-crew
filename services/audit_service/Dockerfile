FROM python:3.12-slim

WORKDIR /app

COPY services/audit_service/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY shared ./shared
COPY evals ./evals
COPY services/__init__.py ./services/__init__.py
COPY services/audit_service ./services/audit_service

EXPOSE 8009

CMD ["uvicorn", "services.audit_service.main:app", "--host", "0.0.0.0", "--port", "8009"]
