# EQUITAB API and Celery worker share this image.
FROM python:3.11-slim AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN apt-get update \
 && apt-get install -y --no-install-recommends build-essential curl \
 && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt ./requirements.txt
COPY solver/requirements.txt ./solver-requirements.txt
RUN pip install -r requirements.txt -r solver-requirements.txt

COPY backend/ ./
# the research solver is importable from the API and the worker
COPY solver/ /app/solver/
ENV PYTHONPATH=/app:/app/solver

RUN useradd --create-home --uid 1000 equitab && chown -R equitab:equitab /app
USER equitab

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD curl -fsS http://localhost:8000/api/v1/health || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
