FROM python:3.12-slim

WORKDIR /app

RUN useradd --create-home --uid 1000 appuser

COPY services/oref_alerts_service/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY shared ./shared
COPY services/__init__.py ./services/__init__.py
COPY services/notification_service/__init__.py ./services/notification_service/__init__.py
COPY services/notification_service/services/__init__.py ./services/notification_service/services/__init__.py
COPY services/notification_service/services/oref_meeting_guard.py ./services/notification_service/services/oref_meeting_guard.py
COPY services/oref_alerts_service ./services/oref_alerts_service

RUN mkdir -p /app/data && chown -R appuser:appuser /app/data

USER appuser

EXPOSE 8017

CMD ["uvicorn", "services.oref_alerts_service.main:app", "--host", "0.0.0.0", "--port", "8017"]
