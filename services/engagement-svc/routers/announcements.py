"""Announcement publish endpoint (P-5.4, QA-07).

``POST /v1/engagement/announcements`` — Principal/Admin/Teacher (RBAC matrix:
``engagement`` = ``full_broadcast`` / ``posts_logs``). Inserts an
``engagement.announcements`` row with ``posted_by_role`` from the authenticated
JWT, then dispatches a push notification to ``target_audience`` via the
``NOTIFICATION_PROVIDER`` (ACS default; Android FCM gateway switchable by env)
and records the dispatch result.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from ppls_core.db import get_db
from ppls_core.dependencies import get_current_user
from ppls_core.logging import get_logger
from ppls_core.rbac import Role, UserPrincipal, require_role

from schemas import AnnouncementCreate, AnnouncementOut
from services.notify import create_provider

logger = get_logger("engagement-svc.announcements")

_PUBLISH_ROLES = (Role.PRINCIPAL, Role.ADMIN_FINANCE, Role.TEACHER)

router = APIRouter(
    prefix="/v1/engagement/announcements",
    tags=["announcements"],
    dependencies=[
        Depends(get_current_user),
        Depends(require_role(*_PUBLISH_ROLES)),
    ],
)


def _posted_by_role(user: UserPrincipal) -> str:
    """The role the announcement is posted under (first publish-capable role)."""
    for role in _PUBLISH_ROLES:
        if role.value in user.roles:
            return role.value
    return user.roles[0]


@router.post("", status_code=201, response_model=AnnouncementOut)
async def publish_announcement(
    payload: AnnouncementCreate,
    db: Annotated[AsyncSession, Depends(get_db)],
    user: Annotated[UserPrincipal, Depends(get_current_user)],
) -> AnnouncementOut:
    """Publish an announcement and notify the target audience."""
    posted_by_role = _posted_by_role(user)
    result = await db.execute(
        text(
            """
            INSERT INTO engagement.announcements (
                title, body, target_audience, posted_by_role
            )
            VALUES (:title, :body, :audience, :role)
            RETURNING announcement_id, title, body, target_audience,
                      posted_by_role, published_at
            """
        ),
        {
            "title": payload.title,
            "body": payload.body,
            "audience": payload.target_audience,
            "role": posted_by_role,
        },
    )
    row = result.first()
    if row is None:
        raise HTTPException(status_code=500, detail="Announcement insert returned no row.")
    await db.commit()

    # Dispatch the notification to the target audience (provider from env).
    provider = create_provider()
    dispatch = await provider.dispatch(
        audience=payload.target_audience,
        title=payload.title,
        body=payload.body,
    )
    # Record the dispatch result.
    logger.info(
        "announcement.notification announcement_id=%s audience=%s provider=%s status=%s",
        row[0],
        dispatch.audience,
        dispatch.provider,
        dispatch.status,
    )

    return AnnouncementOut(
        announcement_id=row[0],
        title=row[1],
        body=row[2],
        target_audience=row[3],
        posted_by_role=row[4],
        published_at=row[5],
    )
