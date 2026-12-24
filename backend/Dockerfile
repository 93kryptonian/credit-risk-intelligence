# Build from the repository root:  docker build -f backend/Dockerfile .
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1

# XGBoost needs the OpenMP runtime.
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /srv
COPY ml ./ml
COPY backend ./backend
# Installed in place so the Alembic migrations stay next to the application package.
RUN pip install -e ./ml -e ./backend && chmod -R a+rX /srv

RUN useradd --system --create-home --uid 10001 cri
USER cri

ENV CRI_ENV=production CRI_BUNDLE_DIR=/models
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=60s --retries=5 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health/live').status==200 else 1)"
ENTRYPOINT ["sh", "/srv/backend/docker-entrypoint.sh"]
