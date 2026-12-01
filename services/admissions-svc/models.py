"""ORM models for the admissions service (P-0.5).

These mirror the ``admissions`` schema created by ``infra/db/001_admissions.sql``
and ``005_admissions_inquiry_nullable.sql``. The service is the source of
truth for these tables; the SQL DDL remains the canonical reference.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ppls_core.base import Base, UUIDPrimaryKeyMixin


class Guardian(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "guardians"
    __table_args__ = {"schema": "admissions"}

    guardian_id = UUIDPrimaryKeyMixin.pk()
    full_name: Mapped[str] = mapped_column(Text, nullable=False)
    email: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    contact_no: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default="now()"
    )

    children: Mapped[list["Child"]] = relationship(back_populates="guardian")


class Child(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "children"
    __table_args__ = (
        UniqueConstraint("guardian_id", "full_name", name="uq_child_guardian_name"),
        {"schema": "admissions"},
    )

    child_id = UUIDPrimaryKeyMixin.pk()
    guardian_id: Mapped[object] = mapped_column(
        ForeignKey("admissions.guardians.guardian_id", ondelete="CASCADE"), nullable=False
    )
    full_name: Mapped[str] = mapped_column(Text, nullable=False)
    birth_date: Mapped[date] = mapped_column(Date, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default="now()"
    )

    guardian: Mapped["Guardian"] = relationship(back_populates="children")


class Enrollment(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "enrollments"
    __table_args__ = (
        UniqueConstraint(
            "child_id", "academic_year", "semester", name="uq_enrollment_child_year_sem"
        ),
        {"schema": "admissions"},
    )

    enrollment_id = UUIDPrimaryKeyMixin.pk()
    child_id: Mapped[object] = mapped_column(
        ForeignKey("admissions.children.child_id", ondelete="CASCADE"), nullable=False
    )
    academic_year: Mapped[str] = mapped_column(Text, nullable=False)
    semester: Mapped[str] = mapped_column(Text, nullable=False)
    grade_level: Mapped[str] = mapped_column(Text, nullable=False)
    section: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default="now()"
    )


class InquiryLead(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "inquiry_leads"
    __table_args__ = (
        UniqueConstraint("parent_name", "contact_no", name="uq_inquiry_parent_contact"),
        {"schema": "admissions"},
    )

    lead_id = UUIDPrimaryKeyMixin.pk()
    parent_name: Mapped[str] = mapped_column(Text, nullable=False)
    contact_no: Mapped[str] = mapped_column(Text, nullable=False)
    target_level: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    lead_status: Mapped[str] = mapped_column(Text, nullable=False, server_default="New Inquiry")
    guardian_id: Mapped[Optional[object]] = mapped_column(
        ForeignKey("admissions.guardians.guardian_id", ondelete="SET NULL"), nullable=True
    )
    child_id: Mapped[Optional[object]] = mapped_column(
        ForeignKey("admissions.children.child_id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default="now()"
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default="now()"
    )


class Document(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "documents"
    __table_args__ = (
        UniqueConstraint(
            "guardian_id", "doc_type", "academic_year", "semester", name="uq_doc_guardian_type_year_sem"
        ),
        {"schema": "admissions"},
    )

    document_id = UUIDPrimaryKeyMixin.pk()
    guardian_id: Mapped[object] = mapped_column(
        ForeignKey("admissions.guardians.guardian_id", ondelete="CASCADE"), nullable=False
    )
    child_id: Mapped[Optional[object]] = mapped_column(
        ForeignKey("admissions.children.child_id", ondelete="SET NULL"), nullable=True
    )
    doc_type: Mapped[str] = mapped_column(Text, nullable=False)
    doc_name: Mapped[str] = mapped_column(Text, nullable=False)
    file_path: Mapped[str] = mapped_column(Text, nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False)
    mime_type: Mapped[str] = mapped_column(Text, nullable=False)
    academic_year: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    semester: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default="now()"
    )


class Fee(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "fees"
    __table_args__ = (
        UniqueConstraint(
            "child_id", "fee_type", "academic_year", "semester", name="uq_fee_child_type_year_sem"
        ),
        {"schema": "admissions"},
    )

    fee_id = UUIDPrimaryKeyMixin.pk()
    child_id: Mapped[object] = mapped_column(
        ForeignKey("admissions.children.child_id", ondelete="CASCADE"), nullable=False
    )
    fee_type: Mapped[str] = mapped_column(Text, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    academic_year: Mapped[str] = mapped_column(Text, nullable=False)
    semester: Mapped[str] = mapped_column(Text, nullable=False)
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default="now()"
    )


class FeeItem(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "fee_items"
    __table_args__ = {"schema": "admissions"}

    fee_item_id = UUIDPrimaryKeyMixin.pk()
    fee_id: Mapped[object] = mapped_column(
        ForeignKey("admissions.fees.fee_id", ondelete="CASCADE"), nullable=False
    )
    item_name: Mapped[str] = mapped_column(Text, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default="now()"
    )


class Payment(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "payments"
    __table_args__ = (
        UniqueConstraint("fee_id", "transaction_no", name="uq_payment_fee_txn"),
        {"schema": "admissions"},
    )

    payment_id = UUIDPrimaryKeyMixin.pk()
    fee_id: Mapped[object] = mapped_column(
        ForeignKey("admissions.fees.fee_id", ondelete="CASCADE"), nullable=False
    )
    transaction_no: Mapped[str] = mapped_column(Text, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    payment_date: Mapped[date] = mapped_column(Date, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default="now()"
    )


class Application(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "applications"
    __table_args__ = (
        UniqueConstraint(
            "child_id", "academic_year", "semester", name="uq_application_child_year_sem"
        ),
        {"schema": "admissions"},
    )

    application_id = UUIDPrimaryKeyMixin.pk()
    child_id: Mapped[object] = mapped_column(
        ForeignKey("admissions.children.child_id", ondelete="CASCADE"), nullable=False
    )
    academic_year: Mapped[str] = mapped_column(Text, nullable=False)
    semester: Mapped[str] = mapped_column(Text, nullable=False)
    application_status: Mapped[str] = mapped_column(Text, nullable=False, server_default="Pending")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default="now()"
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default="now()"
    )


class ApplicationDocument(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "application_documents"
    __table_args__ = (
        UniqueConstraint("application_id", "doc_type", name="uq_appdoc_application_type"),
        {"schema": "admissions"},
    )

    app_doc_id = UUIDPrimaryKeyMixin.pk()
    application_id: Mapped[object] = mapped_column(
        ForeignKey("admissions.applications.application_id", ondelete="CASCADE"), nullable=False
    )
    doc_type: Mapped[str] = mapped_column(Text, nullable=False)
    file_path: Mapped[str] = mapped_column(Text, nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False)
    mime_type: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default="now()"
    )


class ApplicationStatus(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "application_statuses"
    __table_args__ = {"schema": "admissions"}

    status_id = UUIDPrimaryKeyMixin.pk()
    application_id: Mapped[object] = mapped_column(
        ForeignKey("admissions.applications.application_id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[str] = mapped_column(Text, nullable=False)
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default="now()"
    )
