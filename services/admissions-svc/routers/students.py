"""Student Bios roster endpoint.

``GET /v1/admissions/students`` — Principal/Admin, Admin/Finance,
Enrolled Parent. Lists students with their bio (profile) data: name, date
of birth, level, enrollment status, enrollment date, plus the guardian's
name, relationship, mobile number, email, and home address (joined from
``admissions.guardians``).

Access rules (same roster semantics as the My Ledger roster,
``GET /v1/billing/ledgers/students``):
  * Staff roles (Principal/Admin, Admin/Finance) see every student.
  * An Enrolled Parent sees only their own children: the JWT ``oid`` must
    match ``admissions.guardians.entra_user_id`` for a guardian of the
    student. An empty list means the parent guards no enrolled student.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from ppls_core.db import get_db
from ppls_core.dependencies import get_current_user
from ppls_core.rbac import Role, UserPrincipal, require_role
from schemas import StudentBioOut
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(
    prefix="/v1/admissions/students",
    tags=["students"],
    dependencies=[
        Depends(get_current_user),
        Depends(require_role(Role.PRINCIPAL, Role.ADMIN_FINANCE, Role.ENROLLED_PARENT)),
    ],
)


@router.get("", response_model=list[StudentBioOut])
async def list_student_bios(
    db: Annotated[AsyncSession, Depends(get_db)],
    user: Annotated[UserPrincipal, Depends(get_current_user)],
) -> list[StudentBioOut]:
    """Return the Student Bios roster — bio + guardian details per student.

    Staff (Principal/Admin, Admin/Finance) get every student; an Enrolled
    Parent gets only their own children (guardian join on the JWT ``oid``).
    Rows are ordered by student name, matching the My Ledger roster.
    """
    is_parent = not user.has_any((Role.PRINCIPAL, Role.ADMIN_FINANCE))
    guardian_filter = (
        ""
        if not is_parent
        else """
            AND EXISTS (
                SELECT 1
                FROM admissions.guardians pg
                WHERE pg.guardian_id = s.guardian_id
                  AND pg.entra_user_id = :eid
            )
"""
    )
    params: dict[str, object] = {} if not is_parent else {"eid": user.user_id}
    rows = (
        await db.execute(
            text(
                f"""
                SELECT s.student_id,
                       s.full_name,
                       s.dob,
                       s.level_enrolled,
                       s.enrollment_status,
                       s.enrolled_at,
                       g.full_name AS guardian_full_name,
                       g.relationship AS guardian_relationship,
                       g.mobile_no AS guardian_mobile_no,
                       g.email AS guardian_email,
                       g.home_address AS guardian_home_address
                FROM admissions.students s
                JOIN admissions.guardians g ON s.guardian_id = g.guardian_id
                WHERE 1=1{guardian_filter}
                ORDER BY s.full_name, s.enrolled_at
"""
            ),
            params,
        )
    ).all()
    return [
        StudentBioOut(
            student_id=row.student_id,
            full_name=row.full_name,
            dob=row.dob,
            level_enrolled=row.level_enrolled,
            enrollment_status=row.enrollment_status,
            enrolled_at=row.enrolled_at,
            guardian_full_name=row.guardian_full_name,
            guardian_relationship=row.guardian_relationship,
            guardian_mobile_no=row.guardian_mobile_no,
            guardian_email=row.guardian_email,
            guardian_home_address=row.guardian_home_address,
        )
        for row in rows
    ]