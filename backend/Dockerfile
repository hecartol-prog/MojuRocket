FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    ML_MODEL_DIR=/app/ml_models

ARG GIT_SHA=unknown
ARG BUILD_TIME=
ARG DEPLOYMENT_TARGET=hostinger-vps
ENV GIT_SHA=$GIT_SHA \
    BUILD_TIME=$BUILD_TIME \
    DEPLOYMENT_TARGET=$DEPLOYMENT_TARGET

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt pyproject.toml ./
RUN pip install --no-cache-dir -r requirements.txt

# ML model storage (persisted via volume) and non-root application user
RUN mkdir -p /app/ml_models \
    && useradd -u 10001 -m -s /bin/bash appuser \
    && chown -R appuser:appuser /app

COPY --chown=appuser:appuser app ./app

USER appuser

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
