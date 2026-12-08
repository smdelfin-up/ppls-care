"""Announcement publish + list endpoints (P-5.4, QA-07).

``POST /v1/engagement/announcements`` — Principal/Admin/Teacher (RBAC matrix:
``engagement`` = ``full_broadcast`` / ``posts_logs``). Inserts an
``engagement.announcements`` row with ``posted_by_role`` from the authenticated
JWT, then dispatches a push notification to ``target_audience`` via the
``NOTIFICATION_PROVIDER`` (ACS default; Android FCM gateway switchable by env)
and records the dispatch result.

``GET /v1/engagement/announcements`` — newest-first list, role-scoped:
staff (Principal/Admin/Teacher) see all rows; an Enrolled Parent sees
``All Parents`` rows plus rows whose ``target_audience`` equals the JWT
``student_level`` claim (401 when the claim is missing — see
``docs/claims.md``). Any other role gets 403.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from ppls_core.db import get_db
from ppls_core.dependencies import get_current_user
from ppls_core.logging import get_logger
from ppls_core.rbac import Role, UserPrincipal, require_role
from schemas import AnnouncementCreate, AnnouncementOut
from services.notify import create_provider
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

logger = get_logger("engagement-svc.announcements")

_PUBLISH_ROLES = (Role.PRINCIPAL, Role.ADMIN_FINANCE, Role.TEACHER)

router = APIRouter(
    prefix="/v1/engagement/announcements",
    tags=["announcements"],
    dependencies=[Depends(get_current_user)],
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
    user: Annotated[UserPrincipal, Depends(require_role(*_PUBLISH_ROLES))],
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


_RETURNING = (
    "announcement_id, title, body, target_audience, posted_by_role, published_at"
)


def _out(row) -> AnnouncementOut:
    return AnnouncementOut(
        announcement_id=row[0],
        title=row[1],
        body=row[2],
        target_audience=row[3],
        posted_by_role=row[4],
        published_at=row[5],
    )


@router.get("", response_model=list[AnnouncementOut])
async def list_announcements(
    db: Annotated[AsyncSession, Depends(get_db)],
    user: Annotated[UserPrincipal, Depends(get_current_user)],
) -> list[AnnouncementOut]:
    """List announcements newest-first, scoped by role.

    Staff (Principal/Admin/Teacher) see every row. An Enrolled Parent sees
    ``All Parents`` rows plus rows whose ``target_audience`` equals the JWT
    ``student_level`` claim (401 when the claim is missing — mirrors the
    feedback ``guardian_ref_id`` pattern; see ``docs/claims.md``). Any other
    role gets 403.
    """
    if user.has_any(_PUBLISH_ROLES):
        where = ""
        params: dict[str, object] = {}
    elif user.has_any(Role.ENROLLED_PARENT):
        level = user.claims.get("student_level")
        if not level:
            raise HTTPException(status_code=401, detail="token missing student_level claim")
        where = "WHERE target_audience = 'All Parents' OR target_audience = :level"
        params = {"level": str(level)}
    else:
        raise HTTPException(status_code=403, detail="forbidden")

    result = await db.execute(
        text(
            f"""
            SELECT {_RETURNING}
            FROM engagement.announcements
            {where}
            ORDER BY published_at DESC
            """
        ),
        params,
    )
    return [_out(row) for row in result]
