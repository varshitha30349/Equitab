"""Liveness and readiness endpoints.

/health   is a liveness probe and never touches a dependency.
/ready    reports each dependency separately so a partial outage is visible
          rather than collapsed into a single boolean.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone

from fastapi import APIRouter
from sqlalchemy import text

from app.core.config import settings
from app.db.session import engine
from app.schemas.common import DependencyHealth, HealthStatus, ReadinessStatus

router = APIRouter(tags=["health"])

API_VERSION = "0.1.0"


@router.get("/health", response_model=HealthStatus)
def health() -> HealthStatus:
    return HealthStatus(
        status="ok",
        service=settings.APP_NAME,
        version=API_VERSION,
        environment=settings.ENVIRONMENT,
        timestamp=datetime.now(timezone.utc),
    )


def _check_database() -> DependencyHealth:
    started = time.perf_counter()
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return DependencyHealth(
            name="postgresql",
            status="ok",
            latency_ms=round((time.perf_counter() - started) * 1000, 2),
        )
    except Exception as exc:  # noqa: BLE001 - surfaced to the operator verbatim
        return DependencyHealth(name="postgresql", status="down", detail=str(exc)[:300])


def _check_redis() -> DependencyHealth:
    started = time.perf_counter()
    try:
        import redis  # imported lazily so the API starts without the package

        client = redis.Redis.from_url(settings.redis_url, socket_connect_timeout=2)
        client.ping()
        return DependencyHealth(
            name="redis",
            status="ok",
            latency_ms=round((time.perf_counter() - started) * 1000, 2),
        )
    except Exception as exc:  # noqa: BLE001
        return DependencyHealth(name="redis", status="down", detail=str(exc)[:300])


def _check_solver() -> DependencyHealth:
    try:
        import ortools
        from ortools.sat.python import cp_model  # noqa: F401

        return DependencyHealth(
            name="ortools-cpsat", status="ok", detail=ortools.__version__
        )
    except Exception as exc:  # noqa: BLE001
        return DependencyHealth(name="ortools-cpsat", status="down", detail=str(exc)[:300])


@router.get("/ready", response_model=ReadinessStatus)
def ready() -> ReadinessStatus:
    deps = [_check_database(), _check_redis(), _check_solver()]
    if all(d.status == "ok" for d in deps):
        overall = "ok"
    elif any(d.status == "ok" for d in deps):
        overall = "degraded"
    else:
        overall = "down"
    return ReadinessStatus(
        status=overall, dependencies=deps, timestamp=datetime.now(timezone.utc)
    )
