"""Expense entry endpoint (P-4.8, QA-06).

``POST /v1/billing/expenses`` — Principal/Admin or Admin/Finance (RBAC matrix:
``cash_flow`` = ``full`` / ``entry_report``). Inserts a ``billing.expenses``
row with ``amount > 0`` (NUMERIC(10,2)). ``recorded_by`` is set from the
authenticated JWT ``oid`` — never from the request body.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from ppls_core.db import get_db
from ppls_core.dependencies import get_current_user
from ppls_core.rbac import Role, UserPrincipal, require_role

from schemas import ExpenseCreate, ExpenseOut

router = APIRouter(
    prefix="/v1/billing/expenses",
    tags=["expenses"],
    dependencies=[
        Depends(get_current_user),
        Depends(require_role(Role.PRINCIPAL, Role.ADMIN_FINANCE)),
    ],
)


@router.post("", status_code=201, response_model=ExpenseOut)
async def create_expense(
    payload: ExpenseCreate,
    db: Annotated[AsyncSession, Depends(get_db)],
    user: Annotated[UserPrincipal, Depends(get_current_user)],
) -> ExpenseOut:
    """Record an operational expense (salaries, utilities, supplies)."""
    result = await db.execute(
        text(
            """
            INSERT INTO billing.expenses (
                category, description, amount, expense_date, recorded_by
            )
            VALUES (:cat, :desc, :amt, :edate, :by)
            RETURNING expense_id, category, description, amount,
                      expense_date, recorded_by, created_at
            """
        ),
        {
            "cat": payload.category,
            "desc": payload.description,
            "amt": payload.amount,
            "edate": payload.expense_date,
            "by": user.user_id,
        },
    )
    row = result.first()
    if row is None:
        raise HTTPException(status_code=500, detail="Expense insert returned no row.")
    await db.commit()

    return ExpenseOut(
        expense_id=row[0],
        category=row[1],
        description=row[2],
        amount=row[3],
        expense_date=row[4],
        recorded_by=row[5],
        created_at=row[6],
    )
