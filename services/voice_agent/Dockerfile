FROM python:3.12-slim

WORKDIR /app

COPY services/voice_agent/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY shared ./shared
COPY services/__init__.py ./services/__init__.py
COPY services/voice_agent ./services/voice_agent

EXPOSE 8081

CMD ["python", "-m", "services.voice_agent.worker", "start"]
