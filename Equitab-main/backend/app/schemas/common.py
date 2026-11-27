"""Shared response envelopes and enums mirrored to the frontend."""

from __future__ import annotations

from datetime import datetime
from typing import Generic, List, Literal, Optional, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class HealthStatus(BaseModel):
    status: Literal["ok", "degraded", "down"]
    service: str
    version: str
    environment: str
    timestamp: datetime


class DependencyHealth(BaseModel):
    name: str
    status: Literal["ok", "down", "unknown"]
    detail: Optional[str] = None
    latency_ms: Optional[float] = None


class ReadinessStatus(BaseModel):
    status: Literal["ok", "degraded", "down"]
    dependencies: List[DependencyHealth]
    timestamp: datetime


class Page(BaseModel, Generic[T]):
    items: List[T]
    total: int
    limit: int = Field(ge=1, le=200)
    offset: int = Field(ge=0)


class ErrorDetail(BaseModel):
    code: str
    message: str
    field: Optional[str] = None


class ErrorResponse(BaseModel):
    error: ErrorDetail
