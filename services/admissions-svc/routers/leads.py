"""Admissions leads endpoints (P-0.5).

Internal endpoints, gated by JWT + RBAC. Per the OpenAPI contract
(``openapi/admissions.yaml``) and the design RBAC matrix, ``GET`` on the lead
list is readable by Principal/Admin, Admin/Finance, **and Teacher** (the
Teacher dashboard and lead pipeline render a read-only view); every other
route here (single-lead fetch, status change, document upload/download) stays
Principal/Admin + Admin/Finance only. The public inquiry intake lives in
:mod:`routers.inquiries`.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from models import Document, InquiryLead
from ppls_core.blobs import BlobDocumentStore
from ppls_core.db import get_db
from ppls_core.dependencies import get_current_user
from ppls_core.rbac import Role, require_role
from schemas import LeadOut, StatusUpdate
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/v1/admissions/leads",
    tags=["Admissions Leads"],
    # Read access for the list endpoint is staff-wide (Teacher included, per
    # the contract's x-roles); write/sensitive routes add their own
    # staff-only guard below.
    dependencies=[
        Depends(get_current_user),
        Depends(require_role(Role.PRINCIPAL, Role.ADMIN_FINANCE, Role.TEACHER)),
    ],
)

# Routes that mutate data or expose documents stay Principal/Admin +
# Admin/Finance only (Teacher is read-only on Admissions per the RBAC matrix).
_STAFF_ONLY = [Depends(require_role(Role.PRINCIPAL, Role.ADMIN_FINANCE))]


def _lead_dict(lead: InquiryLead) -> dict:
    return {
        "lead_id": str(lead.lead_id),
        "child_name": lead.child_name,
        "child_dob": lead.child_dob.isoformat() if lead.child_dob else None,
        "parent_name": lead.parent_name,
        "contact_no": lead.contact_no,
        "target_level": lead.target_level,
        "source": lead.source,
        "email": lead.email,
        "lead_status": lead.lead_status,
        "created_at": lead.created_at.isoformat(),
        "updated_at": lead.updated_at.isoformat(),
    }


@router.get("")
async def list_leads(
    db: Annotated[AsyncSession, Depends(get_db)],
    lead_status: Annotated[str | None, Query(alias="lead_status")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[dict]:
    query = select(InquiryLead)
    if lead_status is not None:
        query = query.where(InquiryLead.lead_status == lead_status)
    result = await db.execute(
        query.order_by(InquiryLead.created_at.desc()).limit(limit).offset(offset)
    )
    leads = result.scalars().all()
    # Return the raw payload; EnvelopeMiddleware wraps it as
    # {success, data, request_id}. (request.state.request_id is never set —
    # the envelope supplies request_id from the X-Request-Id header.)
    return [LeadOut.model_validate(_lead_dict(l)).model_dump() for l in leads]


@router.get("/{lead_id}", dependencies=_STAFF_ONLY)
async def get_lead(
    db: Annotated[AsyncSession, Depends(get_db)],
    lead_id: uuid.UUID,
) -> dict:
    result = await db.execute(select(InquiryLead).where(InquiryLead.lead_id == lead_id))
    lead = result.scalar_one_or_none()
    if lead is None:
        raise HTTPException(status_code=404, detail="Lead not found.")
    return LeadOut.model_validate(_lead_dict(lead)).model_dump()


# PATCH is the contract method (openapi/admissions.yaml transitionLeadStatus,
# used by the frontend LeadPipeline); POST is kept as a legacy alias (P-3.5).
@router.post("/{lead_id}/status", dependencies=_STAFF_ONLY)
@router.patch("/{lead_id}/status", dependencies=_STAFF_ONLY)
async def update_lead_status(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    lead_id: uuid.UUID,
    payload: StatusUpdate,
) -> dict:
    result = await db.execute(select(InquiryLead).where(InquiryLead.lead_id == lead_id))
    lead = result.scalar_one_or_none()
    if lead is None:
        raise HTTPException(status_code=404, detail="Lead not found.")
    lead.lead_status = payload.status
    lead.updated_at = datetime.now(UTC)
    await db.commit()
    # expire_on_commit drops the loaded state; reload so the full Lead can be
    # returned (spec 200 -> Lead; LeadPipeline swaps the card in place).
    await db.refresh(lead)
    await request.app.state.event_grid.publish(
        "admissions.lead.status.changed",
        f"/admissions/leads/{lead_id}",
        {"lead_id": str(lead_id), "status": payload.status},
    )
    return LeadOut.model_validate(_lead_dict(lead)).model_dump()


@router.post("/documents", dependencies=_STAFF_ONLY)
async def upload_document(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    guardian_id: uuid.UUID = Query(...),
    doc_type: str = Query(...),
    child_id: uuid.UUID | None = Query(default=None),
    academic_year: str | None = Query(default=None),
    semester: str | None = Query(default=None),
    file: UploadFile = File(...),
) -> dict:
    blob_store: BlobDocumentStore = request.app.state.blob_store
    content = await file.read()
    if not content:
        raise HTTPException(status_code=422, detail="Uploaded file is empty.")
    path = f"guardians/{guardian_id}/{doc_type}"
    await blob_store.upload(path, content)
    doc = Document(
        guardian_id=guardian_id,
        child_id=child_id,
        doc_type=doc_type,
        doc_name=file.filename or doc_type,
        file_path=f"blob://{blob_store.container}/{path}",
        file_size=len(content),
        mime_type=file.content_type or "application/octet-stream",
        academic_year=academic_year,
        semester=semester,
    )
    db.add(doc)
    await db.commit()
    await db.refresh(doc)
    await request.app.state.event_grid.publish(
        "admissions.document.created",
        f"/admissions/guardians/{guardian_id}/documents/{doc.document_id}",
        {"document_id": str(doc.document_id), "guardian_id": str(guardian_id), "doc_type": doc_type},
    )
    return {
        "document_id": str(doc.document_id),
        "doc_type": doc_type,
        "file_path": doc.file_path,
        "file_size": len(content),
    }


@router.get("/documents/{document_id}/download", dependencies=_STAFF_ONLY)
async def download_document(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    document_id: uuid.UUID,
) -> dict:
    result = await db.execute(select(Document).where(Document.document_id == document_id))
    doc = result.scalar_one_or_none()
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    blob_store: BlobDocumentStore = request.app.state.blob_store
    expires_at = datetime.now(UTC) + timedelta(hours=1)
    url, _ = blob_store.generate_read_sas(doc.file_path, expires_at)
    return {"download_url": url, "expires_at": expires_at.isoformat()}
