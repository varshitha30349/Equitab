"""Aggregate router for API v1."""

from fastapi import APIRouter

from app.api.v1 import experiments, health, instances, pipeline

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(instances.router)
api_router.include_router(pipeline.router)
api_router.include_router(experiments.router)
