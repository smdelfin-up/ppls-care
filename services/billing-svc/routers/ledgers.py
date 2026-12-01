"""Ledger read endpoint (QA-04, P-4.5).

``GET /v1/billing/ledgers/{studentId}`` — JWT + RBAC (Principal/Admin,
Admin/Finance, Enrolled Parent). Returns the student's ledger with installments,
discounts, current balance, and ledger_status.

Access rules:
  * Staff roles (Principal/Admin, Admin/Finance) may read any student's ledger.
  * An Enrolled Parent may only read their own child's ledger: the JWT ``oid``
    must match ``admissions.guardians.entra_user_id`` for a guardian of the
    student (cross-schema read-only join). A non-owner parent gets 403.
  * A missing ledger (no rows for the student) gets 404 — checked first.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from ppls_core.db import get_db
from ppls_core.dependencies import get_current_user
from ppls_core.rbac import Role, UserPrincipal, require_role

from schemas import LedgerOut
from services.ledger_service import build_ledger_out, fetch_ledger

router = APIRouter(
    prefix="/v1/billing/ledgers",
    tags=["ledgers"],
    dependencies=[
        Depends(get_current_user),
        Depends(require_role(Role.PRINCIPAL, Role.ADMIN_FINANCE, Role.ENROLLED_PARENT)),
    ],
)


async def _is_guardian_of(
    db: AsyncSession, student_id: uuid.UUID, entra_user_id: str
) -> bool:
    """True if ``entra_user_id`` is a guardian of ``student_id`` (cross-schema read)."""
    row = (
        await db.execute(
            text(
                """
                SELECT 1
                FROM admissions.students s
                JOIN admissions.guardians g ON s.guardian_id = g.guardian_id
                WHERE s.student_id = :sid AND g.entra_user_id = :eid
                LIMIT 1
                """
            ),
            {"sid": student_id, "eid": entra_user_id},
        )
    ).first()
    return row is not None


@router.get("/{student_id}", response_model=LedgerOut)
async def get_ledger(
    student_id: uuid.UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    user: Annotated[UserPrincipal, Depends(get_current_user)],
) -> LedgerOut:
    """Return a student's ledger with installments and balance (QA-04)."""
    fetched = await fetch_ledger(db, student_id)
    if fetched is None:
        raise HTTPException(status_code=404, detail="Ledger not found.")
    ledger, fee, payments = fetched

    # Enrolled parents may only read their own child's ledger; staff roles may read any.
    if not user.has_any((Role.PRINCIPAL, Role.ADMIN_FINANCE)):
        if not await _is_guardian_of(db, student_id, user.user_id):
            raise HTTPException(status_code=403, detail="forbidden")

    return build_ledger_out(ledger, fee, payments)
