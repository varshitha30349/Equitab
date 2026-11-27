"""Celery application.

Long-running work (solving, diagnosis, repair generation, equity sweeps) runs
here rather than in a request handler. Diagnosis on a realistic instance has
been measured in minutes, so it can never sit inside an HTTP request.
"""

from __future__ import annotations

from celery import Celery

from app.core.config import settings

celery_app = Celery(
    "equitab",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=["app.workers.tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,       # long tasks: do not hoard
    result_expires=60 * 60 * 24 * 7,
    task_time_limit=60 * 60,            # hard ceiling of one hour
    task_soft_time_limit=60 * 55,
)
