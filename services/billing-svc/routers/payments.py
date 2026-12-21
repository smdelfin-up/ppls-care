"""Proof-of-payment upload endpoint (P-4.6) + staff payment list (P-6.7).

``POST /v1/billing/payments/proof`` — JWT + RBAC (Enrolled Parent; staff
Principal/Admin, Admin/Finance also allowed). Accepts a proof URL + reference
no + channel and inserts a ``billing.payments`` row with
``verification_sts='Pending'`` and ``amount_paid > 0``.

This endpoint does NOT change the ledger balance — verification (P-4.7) is
what decrements it.

Access rules:
  * Staff roles (Principal/Admin, Admin/Finance) may submit proof for any ledger.
  * An Enrolled Parent may only submit proof for their own child's ledger: the
    JWT ``oid`` must match ``admissions.guardians.entra_user_id`` for a guardian
    of the ledger's student (cross-schema read-only join). A non-owner parent
    gets 403.
  * A missing ledger (no row for the ledger_id) gets 404 — checked first.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from ppls_core.db import get_db
from ppls_core.dependencies import get_current_user
from ppls_core.rbac import Role, UserPrincipal, require_role
from schemas import PaymentOut, ProofSubmit, VerificationStatus
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(
    prefix="/v1/billing/payments",
    tags=["payments"],
    dependencies=[
        Depends(get_current_user),
        Depends(require_role(Role.PRINCIPAL, Role.ADMIN_FINANCE, Role.ENROLLED_PARENT)),
    ],
)


async def _ledger_student_id(db: AsyncSession, ledger_id: uuid.UUID) -> uuid.UUID | None:
    """Return the ledger's ``student_ref_id``, or ``None`` if it does not exist."""
    row = (
        await db.execute(
            text(
                """
                SELECT student_ref_id
                FROM billing.student_ledgers
                WHERE ledger_id = :lid
                LIMIT 1
                """
            ),
            {"lid": ledger_id},
        )
    ).first()
    if row is None:
        return None
    return row[0]


async def _is_guardian_of_student(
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


@router.post("/proof", status_code=201, response_model=PaymentOut)
async def submit_proof(
    payload: ProofSubmit,
    db: Annotated[AsyncSession, Depends(get_db)],
    user: Annotated[UserPrincipal, Depends(get_current_user)],
) -> PaymentOut:
    """Submit proof of payment for a ledger (creates a Pending payment)."""
    student_id = await _ledger_student_id(db, payload.ledger_id)
    if student_id is None:
        raise HTTPException(status_code=404, detail="Ledger not found.")

    # Enrolled parents may only submit proof for their own child's ledger; staff may.
    if not user.has_any((Role.PRINCIPAL, Role.ADMIN_FINANCE)) and not await _is_guardian_of_student(
        db, student_id, user.user_id
    ):
        raise HTTPException(status_code=403, detail="forbidden")

    result = await db.execute(
        text(
            """
            INSERT INTO billing.payments (
                ledger_id, amount_paid, payment_channel, reference_no,
                proof_blob_url, verification_sts
            )
            VALUES (
                :lid, :amt, :channel, :ref, :proof, 'Pending'
            )
            RETURNING payment_id, ledger_id, amount_paid, payment_channel,
                      reference_no, proof_blob_url, verification_sts,
                      verified_by, paid_at, receipt_blob_path,
                      receipt_uploaded_by, receipt_uploaded_at
            """
        ),
        {
            "lid": payload.ledger_id,
            "amt": payload.amount_paid,
            "channel": payload.payment_channel.value,
            "ref": payload.reference_no,
            "proof": payload.proof_url,
        },
    )
    row = result.first()
    await db.commit()

    return PaymentOut(
        payment_id=row[0],
        ledger_id=row[1],
        amount_paid=row[2],
        payment_channel=row[3],
        reference_no=row[4],
        proof_blob_url=row[5],
        verification_sts=row[6],
        verified_by=row[7],
        paid_at=row[8],
        receipt_blob_path=row[9],
        receipt_uploaded_by=row[10],
        receipt_uploaded_at=row[11],
    )


# ---------------------------------------------------------------------------
# Staff-only payment list (P-6.7) — separate router because the router-level
# dependency above also allows Enrolled Parents (who may submit proof but must
# not list other students' payments).
# ---------------------------------------------------------------------------
staff_router = APIRouter(
    prefix="/v1/billing/payments",
    tags=["payments"],
    dependencies=[
        Depends(get_current_user),
        Depends(require_role(Role.PRINCIPAL, Role.ADMIN_FINANCE)),
    ],
)


@staff_router.get("", response_model=list[PaymentOut])
async def list_payments(
    db: Annotated[AsyncSession, Depends(get_db)],
    verification_sts: Annotated[
        VerificationStatus | None,
        Query(description="Filter by verification status (default: all statuses)."),
    ] = None,
) -> list[PaymentOut]:
    """List payments, newest first (staff: Principal/Admin, Admin/Finance)."""
    where = ""
    params: dict = {}
    if verification_sts is not None:
        where = "WHERE verification_sts = :sts"
        params["sts"] = verification_sts.value
    result = await db.execute(
        text(
            """
            SELECT payment_id, ledger_id, amount_paid, payment_channel,
                   reference_no, proof_blob_url, verification_sts,
                   verified_by, paid_at, receipt_blob_path,
                   receipt_uploaded_by, receipt_uploaded_at
            FROM billing.payments
            """
            + where
            + """
            ORDER BY paid_at DESC
            """
        ),
        params,
    )
    return [
        PaymentOut(
            payment_id=row[0],
            ledger_id=row[1],
            amount_paid=row[2],
            payment_channel=row[3],
            reference_no=row[4],
            proof_blob_url=row[5],
            verification_sts=row[6],
            verified_by=row[7],
            paid_at=row[8],
            receipt_blob_path=row[9],
            receipt_uploaded_by=row[10],
            receipt_uploaded_at=row[11],
        )
        for row in result.all()
    ]
