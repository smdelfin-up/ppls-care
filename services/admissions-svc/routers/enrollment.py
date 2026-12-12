"""Enrollment endpoint (QA-02, P-3.6).

POST /v1/admissions/leads/{leadId}/enroll — staff-gated (JWT + RBAC:
Principal/Admin or Admin/Finance). Creates an ``admissions.guardians`` row and
an ``admissions.students`` row (``enrollment_status = 'Active'``), sets the
lead to ``Enrolled``, and emits the ``StudentEnrolled`` event consumed by
billing-svc to initialize the student ledger.

Idempotency is provided by the shared ``IdempotencyMiddleware``: a retried POST
carrying the same ``Idempotency-Key`` replays the original 201 instead of
double-inserting.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from ppls_core.db import get_db
from ppls_core.dependencies import get_current_user
from ppls_core.rbac import Role, require_role
from schemas import LeadEnroll, StudentOut
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(
    prefix="/v1/admissions/leads",
    tags=["enrollment"],
    dependencies=[
        Depends(get_current_user),
        Depends(require_role(Role.PRINCIPAL, Role.ADMIN_FINANCE)),
    ],
)


@router.post("/{lead_id}/enroll", status_code=201, response_model=StudentOut)
async def enroll_lead(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    lead_id: uuid.UUID,
    payload: LeadEnroll,
) -> dict:
    """Enroll a lead: create guardian + student, mark the lead Enrolled, emit event."""
    async with db.begin():
        lead_status = (
            await db.execute(
                text("SELECT lead_status FROM admissions.inquiry_leads WHERE lead_id = :id"),
                {"id": lead_id},
            )
        ).scalar_one_or_none()
        if lead_status is None:
            raise HTTPException(status_code=404, detail="Lead not found.")
        if lead_status == "Enrolled":
            raise HTTPException(status_code=409, detail="Lead is already enrolled.")

        guardian_id = (
            await db.execute(
                text(
                    """
                    INSERT INTO admissions.guardians
                        (entra_user_id, full_name, mobile_no, email, relationship,
                         home_address)
                    VALUES
                        (:entra_user_id, :full_name, :mobile_no, :email, :relationship,
                         :home_address)
                    RETURNING guardian_id
                    """
                ),
                {
                    "entra_user_id": str(uuid.uuid4()),
                    "full_name": payload.guardian.full_name,
                    "mobile_no": payload.guardian.mobile_no,
                    "email": payload.guardian.email,
                    "relationship": payload.guardian.relationship,
                    "home_address": payload.guardian.home_address,
                },
            )
        ).scalar_one()

        student = (
            await db.execute(
                text(
                    """
                    INSERT INTO admissions.students
                        (lead_id, guardian_id, full_name, dob, level_enrolled, enrollment_status)
                    VALUES
                        (:lead_id, :guardian_id, :full_name, :dob, :level_enrolled, 'Active')
                    RETURNING student_id, enrolled_at
                    """
                ),
                {
                    "lead_id": lead_id,
                    "guardian_id": guardian_id,
                    "full_name": payload.student.full_name,
                    "dob": payload.student.dob,
                    "level_enrolled": payload.level_enrolled,
                },
            )
        ).one()

        await db.execute(
            text(
                """
                UPDATE admissions.inquiry_leads
                SET lead_status = 'Enrolled', updated_at = now()
                WHERE lead_id = :id
                """
            ),
            {"id": lead_id},
        )

    student_id, enrolled_at = student[0], student[1]

    # Publish after commit so the event only fires for persisted data. billing-svc
    # consumes this to initialize the student ledger (student_ref_id = student_id).
    await request.app.state.event_grid.publish(
        "admissions.student.enrolled",
        f"/admissions/students/{student_id}",
        {
            "student_id": str(student_id),
            "lead_id": str(lead_id),
            "guardian_id": str(guardian_id),
            "full_name": payload.student.full_name,
            "level_enrolled": payload.level_enrolled,
            "school_year": payload.school_year,
            "enrollment_status": "Active",
            "enrolled_at": enrolled_at.isoformat(),
        },
    )

    return {
        "student_id": student_id,
        "lead_id": lead_id,
        "guardian_id": guardian_id,
        "full_name": payload.student.full_name,
        "dob": payload.student.dob,
        "level_enrolled": payload.level_enrolled,
        "enrollment_status": "Active",
        "enrolled_at": enrolled_at,
    }
