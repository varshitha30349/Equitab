"""Application settings, loaded from the environment.

No secret is ever hardcoded. Every value below can be overridden by an
environment variable of the same name, or by a .env file in development.
"""

from __future__ import annotations

from functools import lru_cache
from typing import List

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    # --- identity ----------------------------------------------------
    APP_NAME: str = "EQUITAB"
    APP_SUBTITLE: str = "Equitable Conflict Repair for Academic Scheduling"
    API_V1_PREFIX: str = "/api/v1"
    ENVIRONMENT: str = "development"
    DEBUG: bool = True

    # --- database ----------------------------------------------------
    POSTGRES_HOST: str = "localhost"
    POSTGRES_PORT: int = 5432
    POSTGRES_USER: str = "equitab"
    POSTGRES_PASSWORD: str = "equitab"
    POSTGRES_DB: str = "equitab"

    # --- broker / result backend -------------------------------------
    REDIS_HOST: str = "localhost"
    REDIS_PORT: int = 6379
    REDIS_DB: int = 0

    # --- cors ---------------------------------------------------------
    # Declared as a plain string: pydantic-settings tries to JSON-decode
    # complex types straight from the environment, which rejects the ordinary
    # comma-separated form. Parsed by CORS_ORIGINS below.
    CORS_ORIGINS_RAW: str = Field(
        default="http://localhost:5173,http://127.0.0.1:5173",
        alias="CORS_ORIGINS",
    )

    # --- solver defaults ---------------------------------------------
    SOLVER_TIME_LIMIT_SECONDS: float = 60.0
    SOLVER_WORKERS: int = 2
    DIAGNOSIS_BUDGET_SECONDS: float = 900.0

    @property
    def CORS_ORIGINS(self) -> List[str]:
        return [o.strip() for o in self.CORS_ORIGINS_RAW.split(",") if o.strip()]

    @property
    def database_url(self) -> str:
        return (
            f"postgresql+psycopg://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}"
            f"@{self.POSTGRES_HOST}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )

    @property
    def redis_url(self) -> str:
        return f"redis://{self.REDIS_HOST}:{self.REDIS_PORT}/{self.REDIS_DB}"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
