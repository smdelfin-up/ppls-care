"""Event Grid consumer webhook for billing-svc (P-4.4).

Azure Event Grid posts a JSON array of event objects to
``POST /v1/billing/events``. This handler dispatches by event type:

  * ``admissions.student.enrolled`` — initializes a student ledger via
    :func:`services.ledger_service.initialize_ledger` (P-4.4).

``billing.payment.verified`` events are acknowledged but need no billing-side
action: the ledger balance was already decremented by the verify endpoint
(P-4.7), the parent notification is handled by engagement-svc (P-5.6), and
official receipts are BIR-issued paper receipts photographed + uploaded by
staff (``routers/receipts.py``, P-4.10 revised) — no receipt generation.

Idempotency is enforced in the service layer: a re-delivered
``StudentEnrolled`` returns the existing ledger. The webhook is therefore
safe to retry.

In production the Event Grid subscription authenticates this endpoint with
its event key (``aeg-sas-key``); that guard is added with the infra work
(Phase 7).
"""

from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends
from ppls_core.db import get_db
from services.ledger_service import initialize_ledger
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/v1/billing/events", tags=["consumers"])

_STUDENT_ENROLLED = "admissions.student.enrolled"


@router.post("")
async def on_event_grid(
    payload: list[dict[str, Any]],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict[str, Any]:
    """Handle an Event Grid batch: ledger initialization per event.

    Returns a summary of ledgers initialized. Always returns 200 so Event
    Grid does not retry events that were already applied (idempotent).
    """
    # Event Grid subscription-validation handshake: when a webhook subscription is
    # created (or re-validated), Event Grid posts a single
    # Microsoft.EventGrid.SubscriptionValidationEvent and expects the validationCode
    # echoed back as {"validationResponse": <code>}.
    validation = next(
        (e for e in payload
         if e.get("eventType") == "Microsoft.EventGrid.SubscriptionValidationEvent"),
        None,
    )
    if validation is not None:
        # validationCode may arrive at the top level or nested in data,
        # depending on the Event Grid schema version in use.
        code = validation.get("validationCode") or (
            validation.get("data") or {}
        ).get("validationCode", "")
        return {"validationResponse": code}

    initialized: list[str] = []
    for event in payload:
        # EventGridEvent schema (the topic's schema) carries the event type in
        # "eventType"; CloudEvent schema carries it in "type". Accept both so
        # deliveries from the topic and legacy CloudEvent-shaped test payloads
        # both dispatch correctly.
        etype = event.get("type") or event.get("eventType")
        data = event.get("data", {})
        if etype == _STUDENT_ENROLLED:
            student_ref_id = UUID(data["student_id"])
            async with db.begin():
                await initialize_ledger(
                    db,
                    student_ref_id,
                    level_enrolled=data["level_enrolled"],
                    school_year=data["school_year"],
                )
            initialized.append(str(student_ref_id))

    return {
        "initialized": len(initialized),
        "student_ref_ids": initialized,
    }
