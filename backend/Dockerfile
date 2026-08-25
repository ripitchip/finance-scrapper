FROM python:3.12-slim AS python-runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

WORKDIR /app

COPY backend/pyproject.toml ./pyproject.toml
COPY backend/app ./app

RUN pip install --no-cache-dir . \
    && useradd --create-home --uid 10001 app \
    && mkdir -p /data \
    && chown -R app:app /app /data

ENV DATA_DIR=/data
EXPOSE 8000

FROM python-runtime AS backend-runtime

USER app
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips=*"]

FROM python-runtime AS scraper-runtime

RUN python -m playwright install --with-deps chromium \
    && chown -R app:app /ms-playwright

USER app
CMD ["python", "-m", "app.worker"]
