"""ORM models for the billing service (P-4.2).

These mirror the ``billing`` schema created by ``infra/db/002_billing.sql``.
The service is the source of truth for these tables; the SQL DDL remains the
canonical reference.

Domain rules: ``student_ledgers.student_ref_id`` is a plain UUID cross-domain
reference to ``admissions`` (deliberately NOT a foreign key); all money
columns are ``NUMERIC(10,2)``.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from ppls_core.base import Base, UUIDPrimaryKeyMixin
from sqlalchemy import (
    Date,
    DateTime,
    ForeignKey,
    Numeric,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column


class FeeSchedule(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "fee_schedules"
    __table_args__ = (
        UniqueConstraint("school_year", "level_name", name="uq_fee_schedule_year_level"),
        {"schema": "billing"},
    )

    fee_id = UUIDPrimaryKeyMixin.pk()
    school_year: Mapped[str] = mapped_column(Text, nullable=False)
    level_name: Mapped[str] = mapped_column(Text, nullable=False)
    tuition_amount: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    sibling_disc_pct: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False, server_default="0.00"
    )


class StudentLedger(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "student_ledgers"
    __table_args__ = {"schema": "billing"}

    ledger_id = UUIDPrimaryKeyMixin.pk()
    student_ref_id: Mapped[object] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    fee_id: Mapped[object] = mapped_column(
        ForeignKey("billing.fee_schedules.fee_id", ondelete="RESTRICT"), nullable=False
    )
    total_due: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    balance: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    ledger_status: Mapped[str] = mapped_column(Text, nullable=False, server_default="Open")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default="now()"
    )


class Payment(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "payments"
    __table_args__ = {"schema": "billing"}

    payment_id = UUIDPrimaryKeyMixin.pk()
    ledger_id: Mapped[object] = mapped_column(
        ForeignKey("billing.student_ledgers.ledger_id", ondelete="RESTRICT"), nullable=False
    )
    amount_paid: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    payment_channel: Mapped[str] = mapped_column(Text, nullable=False)
    reference_no: Mapped[str | None] = mapped_column(Text, nullable=True)
    proof_blob_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    verification_sts: Mapped[str] = mapped_column(
        Text, nullable=False, server_default="Pending"
    )
    verified_by: Mapped[str | None] = mapped_column(Text, nullable=True)
    paid_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default="now()"
    )
    receipt_blob_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    receipt_uploaded_by: Mapped[str | None] = mapped_column(Text, nullable=True)
    receipt_uploaded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class Expense(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "expenses"
    __table_args__ = {"schema": "billing"}

    expense_id = UUIDPrimaryKeyMixin.pk()
    category: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    expense_date: Mapped[date] = mapped_column(Date, nullable=False)
    recorded_by: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default="now()"
    )
