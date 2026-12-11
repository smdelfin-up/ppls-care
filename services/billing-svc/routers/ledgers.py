"""Ledger read endpoints (QA-04, P-4.5).

``GET /v1/billing/ledgers/{studentId}`` — JWT + RBAC (Principal/Admin,
Admin/Finance, Enrolled Parent). Returns the student's ledger with installments,
discounts, current balance, and ledger_status.

``GET /v1/billing/ledgers/students`` — Principal/Admin, Admin/Finance,
Enrolled Parent. The My Ledger roster: every student for staff, only the
caller's own children for a parent (guardian join on the JWT ``oid``). Each
row carries ``enrollment_status`` (frontend splits Current vs Previous) and
the student's ledger summary (``has_ledger`` / ``ledger_status`` /
``balance`` / ``school_year``, null when no ledger exists yet).

``GET /v1/billing/ledgers/me`` — Enrolled Parent only. Resolves the caller's
own child ledger(s) from the JWT ``oid`` (guardian join), so the My Ledger
page never asks a parent for a memorizable student UUID.

Access rules:
  * Staff roles (Principal/Admin, Admin/Finance) may read any student's ledger.
  * An Enrolled Parent may only read their own child's ledger: the JWT ``oid``
    must match ``admissions.guardians.entra_user_id`` for a guardian of the
    student (cross-schema read-only join). A non-owner parent gets 403.
  * A missing ledger (no rows for the student) gets 404 — checked first.
  * ``/me`` returns 200 with an empty list when the parent guards no student
    with a ledger yet (e.g. enrollment not processed).
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from ppls_core.db import get_db
from ppls_core.dependencies import get_current_user
from ppls_core.rbac import Role, UserPrincipal, require_role
from schemas import LedgerOut, LedgerStudentOut
from services.ledger_service import (
    build_ledger_out,
    fetch_ledger,
    fetch_ledger_students,
    fetch_ledgers_for_guardian,
)
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(
    prefix="/v1/billing/ledgers",
    tags=["ledgers"],
    dependencies=[
        Depends(get_current_user),
        Depends(require_role(Role.PRINCIPAL, Role.ADMIN_FINANCE, Role.ENROLLED_PARENT)),
    ],
)

# My Ledger roster router (staff + parent). Registered BEFORE ``router`` in
# app.py so the literal ``/students`` path wins over ``/{student_id}``.
students_router = APIRouter(
    prefix="/v1/billing/ledgers",
    tags=["ledgers"],
    dependencies=[
        Depends(get_current_user),
        Depends(require_role(Role.PRINCIPAL, Role.ADMIN_FINANCE, Role.ENROLLED_PARENT)),
    ],
)

# Parent-only "my children" router. Registered BEFORE ``router`` in app.py so
# the literal ``/me`` path wins over the ``/{student_id}`` UUID route.
me_router = APIRouter(
    prefix="/v1/billing/ledgers",
    tags=["ledgers"],
    dependencies=[
        Depends(get_current_user),
        Depends(require_role(Role.ENROLLED_PARENT)),
    ],
)


async def _is_guardian_of(
    db: AsyncSession, student_id: uuid.UUID, entra_user_id: str
) -> bool:
    """True if ``entra_user_id`` is a guardian of ``student_id`` (cross-schema read)."""
    row = (
        await db.execute(
            text(
                """
                SELECT 1
                FROM admissions.students s
                JOIN admissions.guardians g ON s.guardian_id = g.guardian_id
                WHERE s.student_id = :sid AND g.entra_user_id = :eid
                LIMIT 1
                """
            ),
            {"sid": student_id, "eid": entra_user_id},
        )
    ).first()
    return row is not None


@students_router.get("/students", response_model=list[LedgerStudentOut])
async def list_ledger_students(
    db: Annotated[AsyncSession, Depends(get_db)],
    user: Annotated[UserPrincipal, Depends(get_current_user)],
) -> list[LedgerStudentOut]:
    """Return the My Ledger roster — Current + Previous students (QA-04 UX).

    Staff (Principal/Admin, Admin/Finance) get every student; an Enrolled
    Parent gets only their own children (guardian join on the JWT ``oid``).
    Each row carries ``enrollment_status`` so the frontend can split the two
    tables (``Active`` = Current; ``Inactive``/``Graduated``/``Withdrawn`` =
    Previous) and a ledger summary (``has_ledger`` / ``ledger_status`` /
    ``balance`` / ``school_year``) — null ledger fields mean billing has not
    created the ledger yet.
    """
    is_parent = not user.has_any((Role.PRINCIPAL, Role.ADMIN_FINANCE))
    return await fetch_ledger_students(db, user.user_id if is_parent else None)


@router.get("/{student_id}", response_model=LedgerOut)
async def get_ledger(
    student_id: uuid.UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    user: Annotated[UserPrincipal, Depends(get_current_user)],
) -> LedgerOut:
    """Return a student's ledger with installments and balance (QA-04)."""
    fetched = await fetch_ledger(db, student_id)
    if fetched is None:
        raise HTTPException(status_code=404, detail="Ledger not found.")
    ledger, fee, payments = fetched

    # Enrolled parents may only read their own child's ledger; staff roles may read any.
    if not user.has_any((Role.PRINCIPAL, Role.ADMIN_FINANCE)) and not await _is_guardian_of(
        db, student_id, user.user_id
    ):
        raise HTTPException(status_code=403, detail="forbidden")

    return build_ledger_out(ledger, fee, payments)


@me_router.get("/me", response_model=list[LedgerOut])
async def get_my_ledgers(
    db: Annotated[AsyncSession, Depends(get_db)],
    user: Annotated[UserPrincipal, Depends(get_current_user)],
) -> list[LedgerOut]:
    """Return the caller's own child ledger(s) — no student UUID needed.

    Enrolled Parent only (router-level RBAC). The JWT ``oid`` is matched
    against ``admissions.guardians.entra_user_id``; every student the parent
    guards with an existing ledger row is returned (usually one). An empty
    list means no ledger exists yet for the parent's children.
    """
    fetched = await fetch_ledgers_for_guardian(db, user.user_id)
    return [build_ledger_out(ledger, fee, payments) for ledger, fee, payments in fetched]
