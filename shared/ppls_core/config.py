"""Environment-driven settings shared by all PPLS-CARE services.

All values are read from the environment (optionally a local ``.env`` file).
Secrets are supplied via Azure Key Vault / environment variables and are never
hardcoded. Missing required environment variables raise a clear Pydantic
validation error at settings construction time.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Shared settings for PPLS-CARE services.

    Environment variables (all required unless noted):
      - DATABASE_URL: async PostgreSQL DSN (asyncpg driver).
      - EVENTGRID_TOPIC_ENDPOINT: Event Grid topic endpoint (publisher side).
      - EVENTGRID_TOPIC_KEY: Event Grid topic key.
      - BLOB_CONNECTION_STRING: Azure Blob Storage connection string.
      - NOTIFICATION_PROVIDER: 'acs' | 'android_gateway' (default 'acs').
      - JWT_AUDIENCE: expected audience for inbound JWTs.
      - CORS_ORIGINS: comma-separated list of allowed origins.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- Database (one Azure Database for PostgreSQL, per-service schema role) ---
    DATABASE_URL: str = Field(
        ...,
        description="Async PostgreSQL DSN, e.g. postgresql+asyncpg://user:pass@host:5432/db",
    )

    # --- Azure Event Grid (publisher side) ---
    EVENTGRID_TOPIC_ENDPOINT: str = Field(..., description="Event Grid topic endpoint URL")
    EVENTGRID_TOPIC_KEY: str = Field(..., description="Event Grid topic access key")

    # --- Azure Blob Storage (student docs / receipts) ---
    BLOB_CONNECTION_STRING: str = Field(..., description="Azure Blob Storage connection string")
    BLOB_CONTAINER: str = Field("ppls-docs", description="Blob container for document uploads")

    # --- Notification provider for engagement-svc ---
    NOTIFICATION_PROVIDER: Literal["acs", "android_gateway"] = Field(
        "acs", description="Notification provider: 'acs' or 'android_gateway'"
    )

    # --- AuthN ---
    JWT_AUDIENCE: str = Field(..., description="Expected JWT audience claim")

    # --- CORS ---
    CORS_ORIGINS: str = Field(
        ..., description="Comma-separated list of allowed CORS origins"
    )

    @property
    def cors_origins_list(self) -> list[str]:
        """CORS_ORIGINS parsed into a list of origins."""
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    """Return the cached ``Settings`` singleton."""
    return Settings()
