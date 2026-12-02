"""ORM models for the engagement service (P-5.2).

These mirror the ``engagement`` schema created by ``infra/db/003_engagement.sql``.
The service is the source of truth for these tables; the SQL DDL remains the
canonical reference.

Domain rules: ``parent_feedback.guardian_ref_id`` is a plain UUID cross-domain
reference to ``admissions.guardians`` (deliberately NOT a foreign key);
announcement audiences are ``'All Parents'`` plus per-level (e.g. ``'Kinder 1'``).
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import CheckConstraint, DateTime, String, Text
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from ppls_core.base import Base, UUIDPrimaryKeyMixin


class Announcement(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "announcements"
    __table_args__ = {"schema": "engagement"}

    announcement_id = UUIDPrimaryKeyMixin.pk()
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    target_audience: Mapped[str] = mapped_column(
        String(50), nullable=False, server_default="All Parents"
    )
    posted_by_role: Mapped[str] = mapped_column(String(50), nullable=False)
    published_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default="now()"
    )


class Feedback(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "parent_feedback"
    __table_args__ = (
        CheckConstraint(
            "status IN ('Open', 'Answered', 'Closed')", name="ck_parent_feedback_status"
        ),
        {"schema": "engagement"},
    )

    feedback_id = UUIDPrimaryKeyMixin.pk()
    guardian_ref_id: Mapped[object] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    category: Mapped[str] = mapped_column(String(50), nullable=False, server_default="Inquiry")
    message: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(25), nullable=False, server_default="Open")
    admin_reply: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    submitted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default="now()"
    )
