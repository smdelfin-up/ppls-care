"""Admissions leads endpoints (P-0.5).

Internal endpoints, gated by JWT + RBAC (Admissions Officer / Admin). The
public inquiry intake lives in :mod:`routers.inquiries`; these endpoints are
for the Admissions Officer to manage leads and their documents.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, File, Query, Request, UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ppls_core.blobs import BlobDocumentStore
from ppls_core.db import get_db
from ppls_core.dependencies import get_current_user
from ppls_core.rbac import Role, require_role

from models import Document, InquiryLead
from schemas import LeadOut, StatusUpdate

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/v1/admissions/leads",
    tags=["Admissions Leads"],
    dependencies=[Depends(get_current_user), Depends(require_role(Role.PRINCIPAL, Role.ADMIN_FINANCE))],
)


def _lead_dict(lead: InquiryLead) -> dict:
    return {
        "lead_id": str(lead.lead_id),
        "parent_name": lead.parent_name,
        "contact_no": lead.contact_no,
        "target_level": lead.target_level,
        "source": lead.source,
        "lead_status": lead.lead_status,
        "created_at": lead.created_at.isoformat(),
        "updated_at": lead.updated_at.isoformat(),
    }


@router.get("")
async def list_leads(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    lead_status: Annotated[str | None, Query(alias="lead_status")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict:
    query = select(InquiryLead)
    if lead_status is not None:
        query = query.where(InquiryLead.lead_status == lead_status)
    result = await db.execute(
        query.order_by(InquiryLead.created_at.desc()).limit(limit).offset(offset)
    )
    leads = result.scalars().all()
    return {
        "success": True,
        "request_id": request.state.request_id,
        "data": [LeadOut.model_validate(_lead_dict(l)).model_dump() for l in leads],
    }


@router.get("/{lead_id}")
async def get_lead(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    lead_id: uuid.UUID,
) -> dict:
    result = await db.execute(select(InquiryLead).where(InquiryLead.lead_id == lead_id))
    lead = result.scalar_one_or_none()
    if lead is None:
        return {
            "success": False,
            "request_id": request.state.request_id,
            "error": {"code": "NOT_FOUND", "message": "Lead not found."},
        }
    return {
        "success": True,
        "request_id": request.state.request_id,
        "data": LeadOut.model_validate(_lead_dict(lead)).model_dump(),
    }


@router.post("/{lead_id}/status")
async def update_lead_status(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    lead_id: uuid.UUID,
    payload: StatusUpdate,
) -> dict:
    result = await db.execute(select(InquiryLead).where(InquiryLead.lead_id == lead_id))
    lead = result.scalar_one_or_none()
    if lead is None:
        return {
            "success": False,
            "request_id": request.state.request_id,
            "error": {"code": "NOT_FOUND", "message": "Lead not found."},
        }
    lead.lead_status = payload.status
    lead.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await request.app.state.event_grid.publish(
        "admissions.lead.status.changed",
        f"/admissions/leads/{lead_id}",
        {"lead_id": str(lead_id), "status": payload.status},
    )
    return {
        "success": True,
        "request_id": request.state.request_id,
        "data": {"lead_id": str(lead_id), "status": payload.status},
    }


@router.post("/documents")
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
        return {
            "success": False,
            "request_id": request.state.request_id,
            "error": {"code": "VALIDATION_ERROR", "message": "Uploaded file is empty."},
        }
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
        "success": True,
        "request_id": request.state.request_id,
        "data": {
            "document_id": str(doc.document_id),
            "doc_type": doc_type,
            "file_path": doc.file_path,
            "file_size": len(content),
        },
    }


@router.get("/documents/{document_id}/download")
async def download_document(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    document_id: uuid.UUID,
) -> dict:
    result = await db.execute(select(Document).where(Document.document_id == document_id))
    doc = result.scalar_one_or_none()
    if doc is None:
        return {
            "success": False,
            "request_id": request.state.request_id,
            "error": {"code": "NOT_FOUND", "message": "Document not found."},
        }
    blob_store: BlobDocumentStore = request.app.state.blob_store
    expires_at = datetime.now(timezone.utc) + timedelta(hours=1)
    url, _ = blob_store.generate_read_sas(doc.file_path, expires_at)
    return {
        "success": True,
        "request_id": request.state.request_id,
        "data": {"download_url": url, "expires_at": expires_at.isoformat()},
    }
