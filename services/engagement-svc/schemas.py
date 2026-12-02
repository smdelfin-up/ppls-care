"""Pydantic v2 schemas for engagement-svc (P-5.3).

Field definitions mirror the engagement DDL (infra/db/003_engagement.sql).
``parent_feedback.guardian_ref_id`` is a plain UUID cross-domain reference to
``admissions.guardians`` (deliberately NOT a foreign key).
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class FeedbackStatus(str, Enum):
    """parent_feedback.status CHECK constraint."""

    OPEN = "Open"
    ANSWERED = "Answered"
    CLOSED = "Closed"


class AnnouncementCreate(BaseModel):
    """POST /v1/engagement/announcements request body (P-5.4).

    ``target_audience`` is 'All Parents' plus per-level (e.g. 'Kinder 1').
    """

    title: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1)
    target_audience: str = Field(default="All Parents", max_length=50)


class AnnouncementOut(BaseModel):
    """announcements ORM output (infra/db/003_engagement.sql)."""

    model_config = ConfigDict(from_attributes=True)

    announcement_id: UUID
    title: str
    body: str
    target_audience: str
    posted_by_role: str
    published_at: datetime


class FeedbackCreate(BaseModel):
    """POST /v1/engagement/feedback request body (P-5.5).

    ``guardian_ref_id`` is taken from the authenticated JWT, not the request
    body, so it cannot be spoofed.
    """

    category: str = Field(default="Inquiry", max_length=50)
    message: str = Field(min_length=1)


class FeedbackReply(BaseModel):
    """PATCH /v1/engagement/feedback/{feedback_id}/reply request body (P-5.6).

    ``status`` moves the feedback to ``Answered``/``Closed``; ``admin_reply``
    is the staff response shown to the guardian.
    """

    admin_reply: str
    status: FeedbackStatus = FeedbackStatus.ANSWERED


class FeedbackOut(BaseModel):
    """parent_feedback ORM output (infra/db/003_engagement.sql)."""

    model_config = ConfigDict(from_attributes=True)

    feedback_id: UUID
    guardian_ref_id: UUID
    category: str
    message: str
    status: FeedbackStatus
    admin_reply: Optional[str] = None
    submitted_at: datetime
