FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 METABOM_PORTAL_STATE=/state
WORKDIR /app
COPY transakcje/requirements.txt transakcje/requirements.txt
RUN python -m pip install --no-cache-dir -r transakcje/requirements.txt
COPY transakcje/ transakcje/
COPY badanie/proby-100000-2026-11-28/zrodlo-ksiegi.zip badanie/proby-100000-2026-11-28/
COPY przyklady/ksiega-m7/ledger.py przyklady/ksiega-m7/
COPY portal/ portal/
RUN mkdir -p /state && chown 10001:10001 /state && chmod 700 /state
USER 10001:10001
EXPOSE 8080
ENTRYPOINT ["python", "-m", "uvicorn", "portal.server:create_app", "--factory", "--host", "0.0.0.0", "--port", "8080", "--no-proxy-headers", "--no-access-log", "--workers", "1", "--limit-concurrency", "48", "--timeout-keep-alive", "5", "--ws", "none"]
