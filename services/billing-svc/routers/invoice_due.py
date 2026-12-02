"""InvoiceDue job trigger endpoint (P-4.9).

``POST /v1/billing/jobs/invoice-due/run`` — Principal/Admin or Admin/Finance
(RBAC matrix: ``billing_ar`` = ``full_configure`` / ``reconcile_receipt``).
Runs the InvoiceDue scan: flags past-due ledgers ``Overdue`` and emits
``billing.invoice.due`` events (consumed by engagement-svc, P-5.6). The
Azure Functions timer (Phase 7) calls this endpoint on a schedule; the body
lets operators/tests pin the scan date and upcoming window.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from ppls_core.db import get_db
from ppls_core.dependencies import get_current_user
from ppls_core.rbac import Role, require_role

from jobs.invoice_due import run_invoice_due_scan
from schemas import InvoiceDueRun

router = APIRouter(
    prefix="/v1/billing/jobs",
    tags=["jobs"],
    dependencies=[
        Depends(get_current_user),
        Depends(require_role(Role.PRINCIPAL, Role.ADMIN_FINANCE)),
    ],
)


@router.post("/invoice-due/run")
async def run_invoice_due_job(
    request: Request,
    payload: InvoiceDueRun,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    """Trigger the InvoiceDue scan (timer-job surface)."""
    return await run_invoice_due_scan(
        db,
        request.app.state.event_grid,
        now=payload.now,
        upcoming_days=payload.upcoming_days,
    )
