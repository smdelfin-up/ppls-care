"""Verify payment endpoint (P-4.7, QA-05).

``PATCH /v1/billing/payments/{payment_id}/verify`` — Principal/Admin or
Admin/Finance. Sets ``verification_sts`` to ``Verified`` (or ``Rejected``);
on ``Verified`` it decrements the ledger ``balance`` by ``amount_paid``
(NUMERIC(10,2), floored at 0), updates ``ledger_status``
(``Partially Paid`` / ``Paid``), and emits the ``billing.payment.verified``
Event Grid event. Re-verifying an already-verified payment returns 409
(idempotent guard).
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ppls_core.db import get_db
from ppls_core.dependencies import get_current_user
from ppls_core.rbac import Role, UserPrincipal, require_role

from models import Payment, StudentLedger
from schemas import VerifyPayment
from services.verify_service import compute_balance_after

router = APIRouter(
    prefix="/v1/billing/payments",
    tags=["payments"],
    dependencies=[
        Depends(get_current_user),
        Depends(require_role(Role.PRINCIPAL, Role.ADMIN_FINANCE)),
    ],
)


@router.patch("/{payment_id}/verify")
async def verify_payment(
    request: Request,
    payment_id: uuid.UUID,
    payload: VerifyPayment,
    db: Annotated[AsyncSession, Depends(get_db)],
    user: Annotated[UserPrincipal, Depends(get_current_user)],
) -> dict:
    payment = (
        await db.execute(select(Payment).where(Payment.payment_id == payment_id))
    ).scalar_one_or_none()
    if payment is None:
        raise HTTPException(status_code=404, detail="Payment not found.")

    # Idempotent guard: re-verifying an already-verified payment -> 409.
    if payment.verification_sts == "Verified":
        raise HTTPException(status_code=409, detail="Payment already verified.")

    ledger = (
        await db.execute(
            select(StudentLedger).where(StudentLedger.ledger_id == payment.ledger_id)
        )
    ).scalar_one()

    decision = payload.decision
    new_balance, new_status = compute_balance_after(
        ledger.balance, ledger.ledger_status, payment.amount_paid, decision
    )

    payment.verification_sts = decision
    payment.verified_by = user.user_id
    if decision == "Verified":
        ledger.balance = new_balance
        ledger.ledger_status = new_status
    await db.commit()

    # Publish after commit so the event only fires for persisted data.
    await request.app.state.event_grid.publish(
        "billing.payment.verified",
        str(payment_id),
        {
            "payment_id": str(payment_id),
            "ledger_id": str(ledger.ledger_id),
            "student_ref_id": str(ledger.student_ref_id),
            "decision": decision,
            "amount_paid": str(payment.amount_paid),
            "balance": str(ledger.balance),
            "ledger_status": ledger.ledger_status,
            "verified_by": user.user_id,
        },
    )
    return {
        "payment_id": str(payment_id),
        "verification_sts": payment.verification_sts,
        "verified_by": payment.verified_by,
        "balance": str(ledger.balance),
        "ledger_status": ledger.ledger_status,
    }