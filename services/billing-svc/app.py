"""billing-svc — FastAPI application factory.

Builds the billing microservice app: JSON request logging (via
``ppls_core``), CORS from shared settings, a liveness probe, the
``StudentEnrolled`` event consumer (P-4.4) that initializes student ledgers,
the ledger read endpoint (P-4.5) ``GET /v1/billing/ledgers/{studentId}``,
the proof-of-payment upload endpoint (P-4.6)
``POST /v1/billing/payments/proof``, the receipt photo endpoints (P-4.10,
revised — BIR paper receipts) ``POST/GET /v1/billing/payments/{id}/receipt``,
plus the InvoiceDue job trigger (P-4.9)
``POST /v1/billing/jobs/invoice-due/run``.
"""

from __future__ import annotations

import time
from contextlib import asynccontextmanager

from consumers import enrolled
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from ppls_core.blobs import BlobDocumentStore
from ppls_core.config import get_settings
from ppls_core.db import create_engine, create_session_factory
from ppls_core.events import EventGridPublisher
from ppls_core.logging import get_logger
from routers import cashflow, expenses, invoice_due, ledgers, payments, receipts, verify
from services.receipt import RECEIPTS_CONTAINER

SERVICE_NAME = "billing-svc"
SERVICE_VERSION = "1.0.0"


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Create shared infra (DB engine, Event Grid) on startup."""
    settings = get_settings()
    engine = create_engine(settings.DATABASE_URL)
    app.state.db_engine = engine
    app.state.db_session_factory = create_session_factory(engine)
    app.state.event_grid = EventGridPublisher(
        settings.EVENTGRID_TOPIC_ENDPOINT,
        settings.EVENTGRID_TOPIC_KEY,
    )
    app.state.blob_store = BlobDocumentStore(
        settings.BLOB_CONNECTION_STRING,
        container=RECEIPTS_CONTAINER,
    )
    try:
        yield
    finally:
        await app.state.event_grid.close()
        await app.state.blob_store.close()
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
    # students_router + me_router first: the literal /v1/billing/ledgers/students
    # and /v1/billing/ledgers/me paths must be matched before the /{student_id}
    # UUID route on the same prefix.
    app.include_router(ledgers.students_router)
    app.include_router(ledgers.me_router)
    app.include_router(ledgers.router)
    app.include_router(payments.router)
    app.include_router(payments.staff_router)
    app.include_router(verify.router)
    app.include_router(receipts.router)
    app.include_router(expenses.router)
    app.include_router(cashflow.router)
    app.include_router(invoice_due.router)

    return app
