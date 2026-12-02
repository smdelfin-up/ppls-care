"""Feedback endpoints (P-5.5, QA-08).

Contract: ``openapi/engagement.yaml`` (``feedback`` tag).

- ``POST /v1/engagement/feedback`` — Enrolled Parent; inserts a
  ``engagement.parent_feedback`` row with ``status = 'Open'`` and
  ``guardian_ref_id`` taken from the authenticated JWT (never the request
  body, so it cannot be spoofed).
- ``GET /v1/engagement/feedback`` — Principal/Admin, Admin/Finance; role-gated
  list of feedback items (newest first).
- ``PATCH /v1/engagement/feedback/{feedbackId}`` — Principal/Admin,
  Admin/Finance; sets ``admin_reply`` and ``status`` (default ``Answered``);
  404 when unknown, 409 when the feedback is already ``Closed``.
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from ppls_core.db import get_db
from ppls_core.dependencies import get_current_user
from ppls_core.logging import get_logger
from ppls_core.rbac import Role, UserPrincipal, require_role

from schemas import FeedbackCreate, FeedbackOut, FeedbackReply

logger = get_logger("engagement-svc.feedback")

_STAFF_ROLES = (Role.PRINCIPAL, Role.ADMIN_FINANCE)

router = APIRouter(
    prefix="/v1/engagement/feedback",
    tags=["feedback"],
    dependencies=[Depends(get_current_user)],
)

_RETURNING = (
    "feedback_id, guardian_ref_id, category, message, status, "
    "admin_reply, submitted_at"
)


def _guardian_ref_id(user: UserPrincipal) -> UUID:
    """The guardian UUID from the JWT claim (identity, not request data)."""
    raw = user.claims.get("guardian_ref_id")
    if raw is None:
        raise HTTPException(status_code=401, detail="token missing guardian_ref_id claim")
    try:
        return UUID(str(raw))
    except ValueError as exc:
        raise HTTPException(status_code=401, detail="invalid guardian_ref_id claim") from exc


def _out(row) -> FeedbackOut:
    return FeedbackOut(
        feedback_id=row[0],
        guardian_ref_id=row[1],
        category=row[2],
        message=row[3],
        status=row[4],
        admin_reply=row[5],
        submitted_at=row[6],
    )


@router.post("", status_code=201, response_model=FeedbackOut)
async def submit_feedback(
    payload: FeedbackCreate,
    db: Annotated[AsyncSession, Depends(get_db)],
    user: Annotated[UserPrincipal, Depends(require_role(Role.ENROLLED_PARENT))],
) -> FeedbackOut:
    """Submit parent feedback; the row starts ``Open``."""
    guardian_ref_id = _guardian_ref_id(user)
    result = await db.execute(
        text(
            f"""
            INSERT INTO engagement.parent_feedback (
                guardian_ref_id, category, message
            )
            VALUES (:guardian, :category, :message)
            RETURNING {_RETURNING}
            """
        ),
        {
            "guardian": guardian_ref_id,
            "category": payload.category,
            "message": payload.message,
        },
    )
    row = result.first()
    if row is None:
        raise HTTPException(status_code=500, detail="Feedback insert returned no row.")
    await db.commit()
    logger.info(
        "feedback.submitted feedback_id=%s guardian_ref_id=%s category=%s status=Open",
        row[0],
        guardian_ref_id,
        payload.category,
    )
    return _out(row)


@router.get("", response_model=list[FeedbackOut])
async def list_feedback(
    db: Annotated[AsyncSession, Depends(get_db)],
    user: Annotated[UserPrincipal, Depends(require_role(*_STAFF_ROLES))],
) -> list[FeedbackOut]:
    """List feedback items (role-gated; newest first)."""
    result = await db.execute(
        text(f"SELECT {_RETURNING} FROM engagement.parent_feedback ORDER BY submitted_at DESC")
    )
    return [_out(row) for row in result]


@router.patch("/{feedback_id}", response_model=FeedbackOut)
async def reply_feedback(
    feedback_id: UUID,
    payload: FeedbackReply,
    db: Annotated[AsyncSession, Depends(get_db)],
    user: Annotated[UserPrincipal, Depends(require_role(*_STAFF_ROLES))],
) -> FeedbackOut:
    """Admin reply: set ``admin_reply`` and move the feedback to ``Answered``."""
    current = await db.execute(
        text("SELECT status FROM engagement.parent_feedback WHERE feedback_id = :id"),
        {"id": feedback_id},
    )
    row = current.first()
    if row is None:
        raise HTTPException(status_code=404, detail="Feedback not found.")
    if row[0] == "Closed":
        raise HTTPException(status_code=409, detail="Feedback already closed.")

    result = await db.execute(
        text(
            f"""
            UPDATE engagement.parent_feedback
            SET admin_reply = :reply, status = :status
            WHERE feedback_id = :id
            RETURNING {_RETURNING}
            """
        ),
        {"reply": payload.admin_reply, "status": payload.status.value, "id": feedback_id},
    )
    row = result.first()
    await db.commit()
    logger.info(
        "feedback.replied feedback_id=%s status=%s actor=%s",
        feedback_id,
        payload.status.value,
        user.user_id,
    )
    return _out(row)
