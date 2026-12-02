"""Ledger initialization business logic (P-4.4).

Consumes the ``admissions.student.enrolled`` domain event and idempotently
creates a ``billing.student_ledgers`` row for the newly enrolled student.

Domain rules
------------
* The ledger is keyed by ``student_ref_id`` (a plain UUID cross-domain
  reference to ``admissions.students`` — deliberately NOT a foreign key).
* The tuition is taken from the ``billing.fee_schedules`` row matching the
  student's ``level_enrolled`` + ``school_year``.
* ``total_due`` = ``tuition_amount`` with ``sibling_disc_pct`` applied, rounded
  to NUMERIC(10,2) (``ROUND_HALF_UP``). The initial ``balance`` equals
  ``total_due`` and ``ledger_status`` starts as ``'Open'``.
* Idempotent: re-delivering the same event (same ``student_ref_id``) returns the
  existing ledger and does NOT insert a duplicate row.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models import FeeSchedule, Payment, StudentLedger
from schemas import InstallmentOut, InstallmentStatus, LedgerOut, LedgerStatus

_CENT = Decimal("0.01")


def _round_money(value: Decimal) -> Decimal:
    """Normalize a Decimal to NUMERIC(10,2) — exactly two decimal places."""
    return value.quantize(_CENT, rounding=ROUND_HALF_UP)


def compute_total_due(tuition_amount: Decimal, sibling_disc_pct: Decimal) -> Decimal:
    """Return ``tuition_amount`` with ``sibling_disc_pct`` applied (NUMERIC(10,2)).

    ``sibling_disc_pct`` is a percentage in [0, 100]. A 15% discount on a
    12000.00 tuition yields 10200.00.
    """
    return _round_money(tuition_amount * (Decimal(100) - sibling_disc_pct) / Decimal(100))


async def initialize_ledger(
    db: AsyncSession,
    student_ref_id: UUID,
    level_enrolled: str,
    school_year: str,
) -> StudentLedger:
    """Idempotently create (or return) the ledger for ``student_ref_id``.

    Looks up the fee schedule for ``level_enrolled`` + ``school_year`` and
    inserts a ``student_ledgers`` row with ``ledger_status='Open'`` and
    ``balance = total_due``. If a ledger already exists for the student it is
    returned unchanged (no duplicate insert).

    Args:
        db: async session (caller owns the transaction).
        student_ref_id: admissions student UUID (cross-domain reference).
        level_enrolled: e.g. ``"Kinder 1"`` — matches ``fee_schedules.level_name``.
        school_year: e.g. ``"2026-2027"`` — matches ``fee_schedules.school_year``.

    Returns:
        The ``StudentLedger`` ORM row.

    Raises:
        HTTPException(404): no fee schedule matches the level + school year.
    """
    existing = (
        await db.execute(
            select(StudentLedger).where(StudentLedger.student_ref_id == student_ref_id)
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing

    fee = (
        await db.execute(
            select(FeeSchedule).where(
                FeeSchedule.level_name == level_enrolled,
                FeeSchedule.school_year == school_year,
            )
        )
    ).scalar_one_or_none()
    if fee is None:
        raise HTTPException(
            status_code=404,
            detail=f"No fee schedule for level '{level_enrolled}' in {school_year}.",
        )

    total_due = compute_total_due(fee.tuition_amount, fee.sibling_disc_pct)
    ledger = StudentLedger(
        student_ref_id=student_ref_id,
        fee_id=fee.fee_id,
        total_due=total_due,
        balance=total_due,
        ledger_status="Open",
    )
    db.add(ledger)
    await db.flush()
    return ledger


async def fetch_ledger(
    db: AsyncSession, student_id: UUID
) -> tuple[StudentLedger, FeeSchedule, list[Payment]] | None:
    """Fetch the student's ledger with its fee schedule and verified payments.

    Returns ``None`` when the student has no ledger row (caller -> 404).
    Payments are limited to ``verification_sts='Verified'`` and ordered by
    ``paid_at`` so the derived installments are deterministic.
    """
    ledger = (
        await db.execute(
            select(StudentLedger).where(StudentLedger.student_ref_id == student_id)
        )
    ).scalar_one_or_none()
    if ledger is None:
        return None
    fee = (
        await db.execute(
            select(FeeSchedule).where(FeeSchedule.fee_id == ledger.fee_id)
        )
    ).scalar_one()
    payments = (
        (
            await db.execute(
                select(Payment)
                .where(Payment.ledger_id == ledger.ledger_id)
                .where(Payment.verification_sts == "Verified")
                .order_by(Payment.paid_at)
            )
        )
        .scalars()
        .all()
    )
    return ledger, fee, payments


def build_ledger_out(
    ledger: StudentLedger, fee: FeeSchedule, payments: list[Payment]
) -> LedgerOut:
    """Assemble the ``LedgerOut`` for a fetched ledger.

    Each verified payment becomes a ``Paid`` installment (``due_date`` = the
    payment's ``paid_at`` date); the outstanding ``balance`` becomes a trailing
    ``Unpaid`` installment. This keeps ``installments`` consistent with
    ``balance`` and ``total_due`` (paid installments + remaining = total_due).
    """
    installments: list[InstallmentOut] = [
        InstallmentOut(
            due_date=p.paid_at.date(),
            amount=p.amount_paid,
            status=InstallmentStatus.PAID,
        )
        for p in payments
    ]
    if ledger.balance > 0:
        installments.append(
            InstallmentOut(
                due_date=date.today(),
                amount=ledger.balance,
                status=InstallmentStatus.UNPAID,
            )
        )
    return LedgerOut(
        ledger_id=ledger.ledger_id,
        student_ref_id=ledger.student_ref_id,
        school_year=fee.school_year,
        level_name=fee.level_name,
        sibling_disc_pct=fee.sibling_disc_pct,
        total_due=ledger.total_due,
        balance=ledger.balance,
        ledger_status=LedgerStatus(ledger.ledger_status),
        installments=installments,
        created_at=ledger.created_at,
    )
