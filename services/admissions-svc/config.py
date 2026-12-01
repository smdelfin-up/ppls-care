"""admissions-svc service settings.

Extends the shared :class:`ppls_core.config.Settings` (UPPERCASE, env-driven
fields) with admissions-specific settings. Shared values (``DATABASE_URL``,
``EVENTGRID_*``, ``BLOB_*``, ``JWT_AUDIENCE``, ``CORS_ORIGINS``) are inherited
from the shared base; add admissions-only fields to :class:`Settings` below.
"""

from __future__ import annotations

from functools import lru_cache

from ppls_core.config import Settings as SharedSettings


class Settings(SharedSettings):
    """admissions-svc settings (shared base + service-specific fields)."""


@lru_cache
def get_settings() -> Settings:
    """Return the cached admissions-svc ``Settings`` singleton."""
    return Settings()