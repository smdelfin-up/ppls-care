"""Pydantic v2 schemas for billing-svc (P-4.3).

Field definitions mirror openapi/billing.yaml (P-2.2) and the billing DDL
(infra/db/002_billing.sql). All money fields are NUMERIC(10,2) — modeled as a
two-decimal ``Decimal`` (``Money``), non-negative.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from enum import Enum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field


def _round_money(value: Decimal) -> Decimal:
    """Normalize a Decimal to NUMERIC(10,2) — exactly two decimal places."""
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


# NUMERIC(10,2): two decimal places, non-negative (all billing money columns).
Money = Annotated[Decimal, AfterValidator(_round_money), Field(ge=0)]


class LedgerStatus(str, Enum):
    """student_ledgers.ledger_status CHECK constraint."""

    OPEN = "Open"
    PARTIALLY_PAID = "Partially Paid"
    PAID = "Paid"
    OVERDUE = "Overdue"


class InstallmentStatus(str, Enum):
    """Installment.status (billing.yaml Installment)."""

    UNPAID = "Unpaid"
    PAID = "Paid"
    OVERDUE = "Overdue"


class PaymentChannel(str, Enum):
    """payments.payment_channel CHECK constraint."""

    CASH = "Cash"
    GCASH = "GCash"
    MAYA = "Maya"
    BANK_TRANSFER = "Bank Transfer"


class VerificationStatus(str, Enum):
    """payments.verification_sts CHECK constraint."""

    PENDING = "Pending"
    VERIFIED = "Verified"
    REJECTED = "Rejected"


class InstallmentOut(BaseModel):
    """One installment line within a ledger (billing.yaml Installment)."""

    model_config = ConfigDict(from_attributes=True)

    due_date: date
    amount: Money
    status: InstallmentStatus


class LedgerOut(BaseModel):
    """GET /v1/billing/ledgers/{studentId} response (billing.yaml Ledger)."""

    model_config = ConfigDict(from_attributes=True)

    ledger_id: UUID
    student_ref_id: UUID
    school_year: str | None = None
    level_name: str | None = None
    sibling_disc_pct: Money | None = Field(default=None, le=100)
    total_due: Money
    balance: Money
    ledger_status: LedgerStatus
    installments: list[InstallmentOut]
    created_at: datetime | None = None


class LedgerStudentOut(BaseModel):
    """GET /v1/billing/ledgers/students response item (My Ledger roster).

    One row per student the caller may view: staff (Principal/Admin,
    Admin/Finance) see every student; an Enrolled Parent sees only the
    students they guard. The ledger columns are ``None`` (``has_ledger``
    false) when the student has no ``billing.student_ledgers`` row yet
    (e.g. enrollment not processed by billing).
    """

    model_config = ConfigDict(from_attributes=True)

    student_id: UUID
    full_name: str
    level_enrolled: str
    enrollment_status: str
    enrolled_at: datetime
    has_ledger: bool
    ledger_status: str | None = None
    balance: Money | None = None
    school_year: str | None = None


class ProofSubmit(BaseModel):
    """POST /v1/billing/payments/proof request body (billing.yaml ProofSubmit)."""

    ledger_id: UUID
    amount_paid: Money = Field(gt=0)
    payment_channel: PaymentChannel
    proof_url: str
    reference_no: str | None = Field(default=None, max_length=100)


class PaymentOut(BaseModel):
    """payments ORM output (billing.yaml Payment)."""

    model_config = ConfigDict(from_attributes=True)

    payment_id: UUID
    ledger_id: UUID
    amount_paid: Money
    payment_channel: PaymentChannel
    reference_no: str | None = None
    proof_blob_url: str | None = None
    verification_sts: VerificationStatus
    verified_by: str | None = None
    paid_at: datetime
    receipt_blob_path: str | None = None
    receipt_uploaded_by: str | None = None
    receipt_uploaded_at: datetime | None = None


class ReceiptUploadOut(BaseModel):
    """POST /v1/billing/payments/{payment_id}/receipt response (P-4.10 rev.).

    PPLS official receipts are BIR-issued paper receipts — the system no
    longer generates receipt PDFs. Staff upload a photo of the paper receipt;
    this is the persisted result (blob URI + upload audit columns).
    """

    payment_id: UUID
    receipt_blob_path: str
    receipt_uploaded_by: str
    receipt_uploaded_at: datetime


class ReceiptViewOut(BaseModel):
    """GET /v1/billing/payments/{payment_id}/receipt response (P-4.10 rev.).

    Read-only Azure Blob SAS URL (~1 hour) for the payment's receipt photo,
    plus the persisted receipt audit fields.
    """

    payment_id: UUID
    receipt_blob_path: str
    receipt_uploaded_by: str | None = None
    receipt_uploaded_at: datetime | None = None
    url: str
    expires_at: datetime


class ExpenseOut(BaseModel):
    """expenses ORM output (infra/db/002_billing.sql)."""

    model_config = ConfigDict(from_attributes=True)

    expense_id: UUID
    category: str
    description: str
    amount: Money
    expense_date: date
    recorded_by: str
    created_at: datetime


class ExpenseCreate(BaseModel):
    """POST /v1/billing/expenses request body (P-4.8, QA-06).

    ``amount`` is NUMERIC(10,2) and must be > 0 (mirrors the DDL CHECK
    constraint). ``recorded_by`` is taken from the authenticated JWT, not the
    request body, so it cannot be spoofed.
    """

    category: str = Field(min_length=1, max_length=60)
    description: str = Field(min_length=1, max_length=255)
    amount: Annotated[Decimal, AfterValidator(_round_money), Field(gt=0)]
    expense_date: date


class CashFlowOut(BaseModel):
    """GET /v1/billing/cashflow response (P-4.8, QA-06).

    All money values are NUMERIC(10,2). ``collections`` is the sum of
    verified payments (``paid_at`` in window); ``expenses`` is the sum of
    expenses (``expense_date`` in window); ``cashflow`` = collections −
    expenses (may be negative).
    """

    model_config = ConfigDict(from_attributes=True)

    from_date: date
    to_date: date
    collections: Money
    expenses: Money
    cashflow: Decimal


class InvoiceDueRun(BaseModel):
    """POST /v1/billing/jobs/invoice-due/run request body (P-4.9).

    ``now`` pins the scan date (defaults to today, UTC) so the timer job is
    testable; ``upcoming_days`` is the forward window (inclusive) in which
    an installment is considered "upcoming".
    """

    now: date | None = None
    upcoming_days: int = Field(default=30, ge=1, le=365)


class VerifyPayment(BaseModel):
    """PATCH /v1/billing/payments/{payment_id}/verify request body (P-4.7, QA-05).

    ``decision`` is ``Verified`` (decrement balance, emit event) or
    ``Rejected`` (leave balance untouched). ``note`` is an optional free-text
    remark recorded for the audit trail.
    """

    decision: Literal["Verified", "Rejected"]
    note: str | None = None