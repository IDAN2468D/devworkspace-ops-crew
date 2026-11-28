FROM python:3.12-slim

WORKDIR /app
COPY services/scheduler_service/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY shared ./shared
COPY services/__init__.py ./services/__init__.py
COPY services/scheduler_service ./services/scheduler_service

EXPOSE 8006
CMD ["uvicorn", "services.scheduler_service.main:app", "--host", "0.0.0.0", "--port", "8006"]
