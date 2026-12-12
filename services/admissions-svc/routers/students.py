"""Student Bios roster + student photos endpoints.

``GET /v1/admissions/students`` — Principal/Admin, Admin/Finance,
Enrolled Parent. Lists students with their bio (profile) data: name, date
of birth, level, enrollment status, enrollment date, plus the guardian's
name, relationship, mobile number, email, and home address (joined from
``admissions.guardians``), and the ``has_headshot`` / ``has_fullbody``
photo flags (008_student_photos.sql).

``GET /v1/admissions/students/{student_id}/photos`` — same roles as the
roster. Returns read-only Azure Blob SAS URLs (~1 hour) for the student's
headshot and full-body photos (``null`` when not on file).

``POST /v1/admissions/students/{student_id}/photos`` — staff-only
(Principal/Admin, Admin/Finance). Multipart upload of a headshot or
full-body photo (``photo_type`` query param); validates the image MIME and
the 5 MB size cap before touching the blob store, then stores the file
under ``students/{student_id}/`` and updates the matching column.

Access rules (same roster semantics as the My Ledger roster,
``GET /v1/billing/ledgers/students``):
  * Staff roles (Principal/Admin, Admin/Finance) see every student.
  * An Enrolled Parent sees only their own children: the JWT ``oid`` must
    match ``admissions.guardians.entra_user_id`` for a guardian of the
    student. An empty list means the parent guards no enrolled student;
    a parent asking for another family's student photos gets 404.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from ppls_core.blobs import BlobDocumentStore
from ppls_core.db import get_db
from ppls_core.dependencies import get_current_user
from ppls_core.rbac import Role, UserPrincipal, require_role
from schemas import StudentBioOut, StudentPhotoUploadOut, StudentPhotoUrlsOut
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

# Photo uploads mutate data, so they stay Principal/Admin + Admin/Finance
# only (Enrolled Parents view their own children's photos, read-only).
_STAFF_ONLY = [Depends(require_role(Role.PRINCIPAL, Role.ADMIN_FINANCE))]

# photo_type -> admissions.students column (008_student_photos.sql).
_PHOTO_TYPE_COLUMNS = {"headshot": "headshot_path", "fullbody": "fullbody_path"}

# Accepted image MIME types -> blob file extension.
_ALLOWED_IMAGE_TYPES = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}

_MAX_PHOTO_BYTES = 5 * 1024 * 1024  # 5 MB cap per photo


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
                       g.home_address AS guardian_home_address,
                       (s.headshot_path IS NOT NULL) AS has_headshot,
                       (s.fullbody_path IS NOT NULL) AS has_fullbody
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
            has_headshot=row.has_headshot,
            has_fullbody=row.has_fullbody,
        )
        for row in rows
    ]


@router.get("/{student_id}/photos", response_model=StudentPhotoUrlsOut)
async def get_student_photos(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    student_id: uuid.UUID,
    user: Annotated[UserPrincipal, Depends(get_current_user)],
) -> dict:
    """Return read-only SAS URLs for the student's headshot + full-body photos.

    Staff (Principal/Admin, Admin/Finance) may fetch any student; an Enrolled
    Parent only their own children (guardian join on the JWT ``oid``) — a
    parent asking for another family's student gets 404, same as if the
    student did not exist. ``null`` URLs mean that photo is not on file.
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
    params: dict[str, object] = {"sid": student_id}
    if is_parent:
        params["eid"] = user.user_id
    row = (
        await db.execute(
            text(
                f"""
                SELECT s.headshot_path,
                       s.fullbody_path
                FROM admissions.students s
                JOIN admissions.guardians g ON s.guardian_id = g.guardian_id
                WHERE s.student_id = :sid{guardian_filter}
"""
            ),
            params,
        )
    ).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Student not found.")

    blob_store: BlobDocumentStore = request.app.state.blob_store
    expires_at = datetime.now(UTC) + timedelta(hours=1)
    headshot_url = (
        blob_store.generate_read_sas(row.headshot_path, expires_at)[0]
        if row.headshot_path
        else None
    )
    fullbody_url = (
        blob_store.generate_read_sas(row.fullbody_path, expires_at)[0]
        if row.fullbody_path
        else None
    )
    return {
        "headshot_url": headshot_url,
        "fullbody_url": fullbody_url,
        "expires_at": expires_at.isoformat(),
    }


@router.post(
    "/{student_id}/photos",
    status_code=201,
    response_model=StudentPhotoUploadOut,
    dependencies=_STAFF_ONLY,
)
async def upload_student_photo(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    student_id: uuid.UUID,
    photo_type: Annotated[str, Query(description="Photo slot: 'headshot' or 'fullbody'.")],
    file: UploadFile = File(...),
) -> dict:
    """Upload (or replace) a student's headshot / full-body photo.

    Staff-only. The image MIME (jpeg/png/webp) and the 5 MB size cap are
    validated **before** the blob store is touched, so invalid uploads never
    create orphan blobs. Re-uploading a slot overwrites the column; the
    previous blob stays in the private container (harmless, superseded).
    """
    if photo_type not in _PHOTO_TYPE_COLUMNS:
        raise HTTPException(
            status_code=422,
            detail="photo_type must be 'headshot' or 'fullbody'.",
        )
    content = await file.read()
    if not content:
        raise HTTPException(status_code=422, detail="Uploaded file is empty.")
    if len(content) > _MAX_PHOTO_BYTES:
        raise HTTPException(
            status_code=422,
            detail="Photo exceeds the 5 MB size limit.",
        )
    extension = _ALLOWED_IMAGE_TYPES.get(file.content_type or "")
    if extension is None:
        raise HTTPException(
            status_code=422,
            detail="Photo must be image/jpeg, image/png, or image/webp.",
        )

    exists = (
        await db.execute(
            text("SELECT 1 FROM admissions.students WHERE student_id = :sid"),
            {"sid": student_id},
        )
    ).first()
    if exists is None:
        raise HTTPException(status_code=404, detail="Student not found.")

    blob_store: BlobDocumentStore = request.app.state.blob_store
    path = f"students/{student_id}/{photo_type}{extension}"
    await blob_store.upload(path, content)
    file_path = f"blob://{blob_store.container}/{path}"

    column = _PHOTO_TYPE_COLUMNS[photo_type]
    await db.execute(
        text(f"UPDATE admissions.students SET {column} = :path WHERE student_id = :sid"),
        {"path": file_path, "sid": student_id},
    )
    await db.commit()

    return {
        "student_id": student_id,
        "photo_type": photo_type,
        "file_path": file_path,
        "file_size": len(content),
    }