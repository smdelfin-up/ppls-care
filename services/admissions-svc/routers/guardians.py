"""Guardians roster endpoint.

``GET /v1/admissions/guardians`` — Principal/Admin, Admin/Finance,
Enrolled Parent. Lists guardians (parents) with their contact details:
name, relationship, mobile number, email, and home address, plus each
guardian's enrolled children (name, level, enrollment status) joined
from ``admissions.students``.

Access rules (mirror the Student Bios roster semantics):
  * Staff roles (Principal/Admin, Admin/Finance) see every guardian.
  * An Enrolled Parent sees only their own guardian record: the JWT
    ``oid`` must match ``admissions.guardians.entra_user_id``.
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from ppls_core.db import get_db
from ppls_core.dependencies import get_current_user
from ppls_core.rbac import Role, UserPrincipal, require_role
from schemas import GuardianChildOut, GuardianOut
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(
    prefix="/v1/admissions/guardians",
    tags=["guardians"],
    dependencies=[
        Depends(get_current_user),
        Depends(require_role(Role.PRINCIPAL, Role.ADMIN_FINANCE, Role.ENROLLED_PARENT)),
    ],
)


@router.get("", response_model=list[GuardianOut])
async def list_guardians(
    db: Annotated[AsyncSession, Depends(get_db)],
    user: Annotated[UserPrincipal, Depends(get_current_user)],
) -> list[GuardianOut]:
    """Return the Guardians roster — contact details + enrolled children.

    Staff (Principal/Admin, Admin/Finance) get every guardian; an Enrolled
    Parent gets only their own guardian record (join on the JWT ``oid``).
    Rows are ordered by guardian name, mirroring the Student Bios roster.
    """
    is_parent = not user.has_any((Role.PRINCIPAL, Role.ADMIN_FINANCE))
    guardian_filter = (
        ""
        if not is_parent
        else """
                AND g.entra_user_id = :eid
"""
    )
    params: dict[str, object] = {} if not is_parent else {"eid": user.user_id}
    rows = (
        await db.execute(
            text(
                f"""
                SELECT g.guardian_id,
                       g.full_name,
                       g.mobile_no,
                       g.email,
                       g.relationship,
                       g.home_address,
                       g.created_at,
                       s.student_id,
                       s.full_name AS child_full_name,
                       s.level_enrolled,
                       s.enrollment_status
                FROM admissions.guardians g
                LEFT JOIN admissions.students s ON s.guardian_id = g.guardian_id
                WHERE 1=1{guardian_filter}
                ORDER BY g.full_name, s.full_name
"""
            ),
            params,
        )
    ).all()
    # Group the child rows under their guardian (dicts preserve SQL order).
    guardians: dict[UUID, GuardianOut] = {}
    for row in rows:
        guardian = guardians.get(row.guardian_id)
        if guardian is None:
            guardian = GuardianOut(
                guardian_id=row.guardian_id,
                full_name=row.full_name,
                mobile_no=row.mobile_no,
                email=row.email,
                relationship=row.relationship,
                home_address=row.home_address,
                created_at=row.created_at,
                children=[],
            )
            guardians[row.guardian_id] = guardian
        if row.student_id is not None:
            guardian.children.append(
                GuardianChildOut(
                    student_id=row.student_id,
                    full_name=row.child_full_name,
                    level_enrolled=row.level_enrolled,
                    enrollment_status=row.enrollment_status,
                )
            )
    return list(guardians.values())