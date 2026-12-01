"""billing-svc — FastAPI application factory.

Builds the billing microservice app: JSON request logging (via
``ppls_core``), CORS from shared settings, a liveness probe, and the
``StudentEnrolled`` event consumer (P-4.4) that initializes student ledgers.
"""

from __future__ import annotations

import time
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from ppls_core.config import get_settings
from ppls_core.db import create_engine, create_session_factory
from ppls_core.logging import get_logger

from consumers import enrolled

SERVICE_NAME = "billing-svc"
SERVICE_VERSION = "1.0.0"


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Create the shared DB engine + session factory on startup."""
    settings = get_settings()
    engine = create_engine(settings.DATABASE_URL)
    app.state.db_engine = engine
    app.state.db_session_factory = create_session_factory(engine)
    try:
        yield
    finally:
        await engine.dispose()


class RequestLoggingMiddleware:
    """Log every request as a single JSON line using ppls_core logging.

    Pure ASGI middleware: records method, path, status code, and duration.
    """

    def __init__(self, app):
        self.app = app
        self.logger = get_logger(SERVICE_NAME)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        start = time.perf_counter()
        status_code = 500

        async def send_wrapper(message):
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            duration_ms = (time.perf_counter() - start) * 1000.0
            self.logger.info(
                "%s %s -> %d (%.1f ms)",
                scope.get("method", ""),
                scope.get("path", ""),
                status_code,
                duration_ms,
            )


def create_app() -> FastAPI:
    """Create and configure the billing-svc FastAPI application."""
    settings = get_settings()

    app = FastAPI(title=SERVICE_NAME, version=SERVICE_VERSION, lifespan=lifespan)
    app.add_middleware(RequestLoggingMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/healthz")
    async def healthz():
        return {"status": "ok"}

    app.include_router(enrolled.router)

    return app
