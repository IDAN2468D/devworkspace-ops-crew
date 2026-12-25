FROM python:3.12-slim

WORKDIR /app

COPY services/israel_lifeops_service/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY shared ./shared
COPY services/__init__.py ./services/__init__.py
COPY services/israel_lifeops_service ./services/israel_lifeops_service
COPY services/israel_lifeops_service/deals_live_scraper.py ./services/israel_lifeops_service/deals_live_scraper.py
COPY services/israel_lifeops_service/deals_history.py ./services/israel_lifeops_service/deals_history.py
COPY services/israel_lifeops_service/deals_intelligence.py ./services/israel_lifeops_service/deals_intelligence.py
COPY services/israel_lifeops_service/deals_v2_router.py ./services/israel_lifeops_service/deals_v2_router.py

EXPOSE 8013

CMD ["uvicorn", "services.israel_lifeops_service.main:app", "--host", "0.0.0.0", "--port", "8013"]
