"""admissions-svc — FastAPI application factory.

Builds the admissions microservice app: JSON request logging (via
``ppls_core``), CORS from shared settings, the response envelope +
idempotency middleware, the public inquiry intake router (P-3.4), and a
liveness probe.
"""

from __future__ import annotations

import time
from contextlib import asynccontextmanager

from config import get_settings
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from middleware import EnvelopeMiddleware, IdempotencyMiddleware
from ppls_core.blobs import BlobDocumentStore
from ppls_core.db import create_engine, create_session_factory
from ppls_core.events import EventGridPublisher
from ppls_core.logging import get_logger
from routers import enrollment, guardians, inquiries, leads, students

SERVICE_NAME = "admissions-svc"
SERVICE_VERSION = "1.0.0"


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Create shared infra (DB engine, blob store, Event Grid) on startup."""
    settings = get_settings()
    engine = create_engine(settings.DATABASE_URL)
    app.state.db_engine = engine
    app.state.db_session_factory = create_session_factory(engine)
    app.state.blob_store = BlobDocumentStore(
        settings.BLOB_CONNECTION_STRING,
        container=settings.BLOB_CONTAINER,
    )
    app.state.event_grid = EventGridPublisher(
        settings.EVENTGRID_TOPIC_ENDPOINT,
        settings.EVENTGRID_TOPIC_KEY,
    )
    try:
        yield
    finally:
        await app.state.blob_store.close()
        await app.state.event_grid.close()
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
    """Create and configure the admissions-svc FastAPI application."""
    settings = get_settings()

    app = FastAPI(title=SERVICE_NAME, version=SERVICE_VERSION, lifespan=lifespan)
    # Last added = outermost. Order (outer -> inner):
    # CORS -> logging -> idempotency -> envelope -> app
    app.add_middleware(EnvelopeMiddleware)
    app.add_middleware(IdempotencyMiddleware)
    app.add_middleware(RequestLoggingMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(inquiries.router)
    app.include_router(leads.router)
    app.include_router(enrollment.router)
    app.include_router(students.router)
    app.include_router(guardians.router)

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        """Liveness probe for Container Apps."""
        return {"status": "ok"}

    return app
