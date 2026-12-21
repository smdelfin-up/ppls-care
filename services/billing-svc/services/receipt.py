"""Receipt photo upload on payments (P-4.10, revised).

PPLS official receipts are BIR-issued paper receipts — the system no longer
generates receipt PDFs. Instead, PPLS staff photograph the paper receipt
handed to the guardian and upload the photo against the payment:

  1. :func:`validate_receipt_image` checks the upload (non-empty, <= 5 MB,
     jpeg/png/webp) **before** the blob store is touched, so invalid uploads
     never create orphan blobs,
  2. :func:`store_receipt_photo` uploads the photo to Azure Blob Storage
     (``ppls-receipts`` container) at ``receipts/{payment_id}{ext}``,
  3. persists the ``blob://`` URI on ``billing.payments.receipt_blob_path``
     together with ``receipt_uploaded_by`` / ``receipt_uploaded_at``.

Re-uploading a payment's receipt replaces the stored URI (the previous blob
stays in the private container — harmless, superseded), mirroring the
student-photo upload pattern (admissions-svc ``routers/students.py``).
"""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import HTTPException
from models import Payment
from sqlalchemy.ext.asyncio import AsyncSession

RECEIPTS_CONTAINER = "ppls-receipts"

# Accepted image MIME types -> blob file extension (same set as student photos).
ALLOWED_IMAGE_TYPES = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}

MAX_RECEIPT_BYTES = 5 * 1024 * 1024  # 5 MB cap per photo


def validate_receipt_image(content: bytes, content_type: str | None) -> str:
    """Validate an uploaded receipt photo; return its blob file extension.

    Raises ``HTTPException(422)`` for empty files, the 5 MB cap, and
    non-image MIME types — all before the blob store is touched.
    """
    if not content:
        raise HTTPException(status_code=422, detail="Uploaded file is empty.")
    if len(content) > MAX_RECEIPT_BYTES:
        raise HTTPException(
            status_code=422, detail="Receipt photo exceeds the 5 MB size limit."
        )
    extension = ALLOWED_IMAGE_TYPES.get(content_type or "")
    if extension is None:
        raise HTTPException(
            status_code=422,
            detail="Receipt photo must be image/jpeg, image/png, or image/webp.",
        )
    return extension


async def store_receipt_photo(
    db: AsyncSession,
    payment: Payment,
    blob_store,
    content: bytes,
    content_type: str | None,
    uploaded_by: str,
) -> str:
    """Upload a receipt photo for ``payment`` and persist its blob URI.

    The caller resolves the payment (404 when missing) and passes the raw
    upload; the image is validated here before the blob store is touched.
    Returns the ``blob://`` URI stored on ``receipt_blob_path``.
    """
    extension = validate_receipt_image(content, content_type)
    path = f"receipts/{payment.payment_id}{extension}"
    uri = await blob_store.upload(path, content)
    payment.receipt_blob_path = uri
    payment.receipt_uploaded_by = uploaded_by
    payment.receipt_uploaded_at = datetime.now(UTC)
    await db.commit()
    return uri