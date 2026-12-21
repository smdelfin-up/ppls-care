"""Receipt photo endpoints (P-4.10, revised — BIR paper receipts).

PPLS official receipts are BIR-issued paper receipts; the system never
generates them. Staff photograph the paper receipt given to the guardian and
upload the photo against the payment:

``POST /v1/billing/payments/{payment_id}/receipt`` — staff-only multipart
upload (jpeg/png/webp, <= 5 MB). Stores the photo in the ``ppls-receipts``
container and persists ``receipt_blob_path`` / ``receipt_uploaded_by`` /
``receipt_uploaded_at`` on the payment. Re-uploading replaces the photo.

``GET /v1/billing/payments/{payment_id}/receipt`` — staff-only. Returns a
read-only Azure Blob SAS URL (~1 hour) for the stored receipt photo; 404
when the payment does not exist or no photo is on file.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from models import Payment
from ppls_core.blobs import BlobDocumentStore
from ppls_core.db import get_db
from ppls_core.dependencies import get_current_user
from ppls_core.rbac import Role, UserPrincipal, require_role
from schemas import ReceiptUploadOut, ReceiptViewOut
from services.receipt import store_receipt_photo
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(
    prefix="/v1/billing/payments",
    tags=["payments"],
    dependencies=[
        Depends(get_current_user),
        Depends(require_role(Role.PRINCIPAL, Role.ADMIN_FINANCE)),
    ],
)


async def _get_payment(db: AsyncSession, payment_id: uuid.UUID) -> Payment:
    """Load the payment row or raise 404 (shared by both endpoints)."""
    payment = await db.get(Payment, payment_id)
    if payment is None:
        raise HTTPException(status_code=404, detail="Payment not found.")
    return payment


@router.post("/{payment_id}/receipt", status_code=201, response_model=ReceiptUploadOut)
async def upload_receipt(
    request: Request,
    payment_id: uuid.UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    user: Annotated[UserPrincipal, Depends(get_current_user)],
    file: UploadFile = File(...),
) -> ReceiptUploadOut:
    """Upload (or replace) the photo of the BIR-issued paper receipt.

    Staff-only. The image MIME (jpeg/png/webp) and the 5 MB size cap are
    validated before the blob store is touched, so invalid uploads never
    create orphan blobs. Re-uploading replaces the stored photo; the previous
    blob stays in the private container (harmless, superseded).
    """
    payment = await _get_payment(db, payment_id)
    content = await file.read()
    uri = await store_receipt_photo(
        db,
        payment,
        request.app.state.blob_store,
        content,
        file.content_type,
        user.user_id,
    )
    return ReceiptUploadOut(
        payment_id=payment.payment_id,
        receipt_blob_path=uri,
        receipt_uploaded_by=payment.receipt_uploaded_by,
        receipt_uploaded_at=payment.receipt_uploaded_at,
    )


@router.get("/{payment_id}/receipt", response_model=ReceiptViewOut)
async def get_receipt(
    request: Request,
    payment_id: uuid.UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ReceiptViewOut:
    """Return a read-only SAS URL (~1 hour) for the payment's receipt photo."""
    payment = await _get_payment(db, payment_id)
    if not payment.receipt_blob_path:
        raise HTTPException(
            status_code=404, detail="No receipt photo uploaded for this payment."
        )
    blob_store: BlobDocumentStore = request.app.state.blob_store
    expires_at = datetime.now(UTC) + timedelta(hours=1)
    url, _ = blob_store.generate_read_sas(payment.receipt_blob_path, expires_at)
    return ReceiptViewOut(
        payment_id=payment.payment_id,
        receipt_blob_path=payment.receipt_blob_path,
        receipt_uploaded_by=payment.receipt_uploaded_by,
        receipt_uploaded_at=payment.receipt_uploaded_at,
        url=url,
        expires_at=expires_at,
    )