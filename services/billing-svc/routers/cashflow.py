"""Cash-flow report endpoint (P-4.8, QA-06).

``GET /v1/billing/cashflow?from=&to=`` — Principal/Admin or Admin/Finance
(RBAC matrix: ``cash_flow`` = ``full`` / ``entry_report``). Returns the
aggregated net cash flow over the inclusive date window:

  collections = SUM(amount_paid) over ``billing.payments`` with
                ``verification_sts = 'Verified'`` and ``paid_at`` in window
  expenses    = SUM(amount) over ``billing.expenses`` with
                ``expense_date`` in window
  cashflow    = collections − expenses

All money values are NUMERIC(10,2). Pending/Rejected payments never count as
collections.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from ppls_core.db import get_db
from ppls_core.dependencies import get_current_user
from ppls_core.rbac import Role, UserPrincipal, require_role

from schemas import CashFlowOut

router = APIRouter(
    prefix="/v1/billing/cashflow",
    tags=["cashflow"],
    dependencies=[
        Depends(get_current_user),
        Depends(require_role(Role.PRINCIPAL, Role.ADMIN_FINANCE)),
    ],
)

_TWO_DP = Decimal("0.01")


def _q2(value: Decimal) -> Decimal:
    """Quantize to 2 decimal places (NUMERIC(10,2) precision)."""
    return value.quantize(_TWO_DP, rounding=ROUND_HALF_UP)


@router.get("", response_model=CashFlowOut)
async def get_cashflow(
    db: Annotated[AsyncSession, Depends(get_db)],
    from_: Annotated[
        date, Query(alias="from", description="Window start (inclusive, ISO date)")
    ],
    to: Annotated[date, Query(description="Window end (inclusive, ISO date)")],
) -> CashFlowOut:
    """Net cash flow = verified collections − expenses over ``[from, to]``."""
    if from_ > to:
        from_, to = to, from_

    collections = (
        await db.execute(
            text(
                """
                SELECT COALESCE(SUM(amount_paid), 0)
                FROM billing.payments
                WHERE verification_sts = 'Verified'
                  AND paid_at >= :start
                  AND paid_at < :end
                """
            ),
            {"start": from_, "end": to + timedelta(days=1)},
        )
    ).scalar_one()

    expenses = (
        await db.execute(
            text(
                """
                SELECT COALESCE(SUM(amount), 0)
                FROM billing.expenses
                WHERE expense_date >= :start AND expense_date <= :end
                """
            ),
            {"start": from_, "end": to},
        )
    ).scalar_one()

    return CashFlowOut(
        from_date=from_,
        to_date=to,
        collections=_q2(Decimal(collections)),
        expenses=_q2(Decimal(expenses)),
        cashflow=_q2(Decimal(collections) - Decimal(expenses)),
    )
