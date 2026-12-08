"""Event Grid consumer webhook for engagement-svc (P-5.6).

Azure Event Grid posts a JSON array of event objects to
``POST /v1/engagement/events``. This handler dispatches by event type:

  * ``billing.payment.verified`` with ``decision == "Verified"`` — sends a
    "payment received" notification to the student's parent. Rejected
    payments are acknowledged but produce no notification.
  * ``billing.invoice.due`` — sends an "installment due/overdue" reminder
    to the student's parent (overdue when ``due_date`` is before today).

Idempotency is enforced per event id: each event id is claimed in
``engagement.processed_events`` (``INSERT ... ON CONFLICT (event_id)
DO NOTHING``) before the notification is dispatched, so a re-delivered
event never triggers a second notification. The webhook always returns 200
so Event Grid does not retry events that were already applied.

In production the Event Grid subscription authenticates this endpoint with
its event key (``aeg-sas-key``); that guard is added with the infra work
(Phase 7).
"""

from __future__ import annotations

from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from ppls_core.db import get_db
from ppls_core.logging import get_logger
from services.notify import create_provider
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

logger = get_logger("engagement-svc.consumers.payments")

router = APIRouter(prefix="/v1/engagement/events", tags=["consumers"])

_PAYMENT_VERIFIED = "billing.payment.verified"
_INVOICE_DUE = "billing.invoice.due"


def _payment_body(data: dict[str, Any]) -> str:
    """Human-readable "payment received" body from the event payload."""
    return (
        f"Payment of {data.get('amount_paid')} received. "
        f"Remaining balance: {data.get('balance')} "
        f"({data.get('ledger_status')})."
    )


def _invoice_title_and_body(data: dict[str, Any]) -> tuple[str, str]:
    """Due/overdue reminder title + body from the event payload."""
    due_date = date.fromisoformat(data["due_date"])
    overdue = due_date < date.today()
    title = "Installment overdue" if overdue else "Installment due"
    verb = "was due" if overdue else "is due"
    body = f"Installment of {data.get('balance')} {verb} {due_date.isoformat()}."
    return title, body


@router.post("")
async def on_event_grid(
    request: Request,
    payload: list[dict[str, Any]],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict[str, Any]:
    """Handle an Event Grid batch: parent notifications per event.

    Returns a summary of notifications sent and events skipped (already
    processed or not notification-worthy). Always returns 200 so Event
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

    notified: list[str] = []
    skipped = 0
    for event in payload:
        # EventGridEvent schema (the topic's schema) carries the event type in
        # "eventType"; CloudEvent schema carries it in "type". Accept both so
        # deliveries from the topic and legacy CloudEvent-shaped test payloads
        # both dispatch correctly.
        etype = event.get("type") or event.get("eventType")
        if etype not in (_PAYMENT_VERIFIED, _INVOICE_DUE):
            continue
        event_id = event.get("id")
        if not event_id:
            # No event id -> cannot deduplicate; skip rather than risk a
            # duplicate notification on re-delivery.
            logger.warning("event.missing_id type=%s", etype)
            skipped += 1
            continue
        data = event.get("data", {})

        # Claim the event id (idempotency): the first delivery wins.
        async with db.begin():
            res = await db.execute(
                text(
                    """
                    INSERT INTO engagement.processed_events (event_id, event_type)
                    VALUES (:event_id, :event_type)
                    ON CONFLICT (event_id) DO NOTHING
                    """
                ),
                {"event_id": event_id, "event_type": etype},
            )
            if res.rowcount == 0:
                skipped += 1
                continue

        if etype == _PAYMENT_VERIFIED:
            if data.get("decision") != "Verified":
                # Rejected payments are acknowledged but produce no notification.
                skipped += 1
                continue
            title = "Payment received"
            body = _payment_body(data)
        else:  # _INVOICE_DUE
            title, body = _invoice_title_and_body(data)

        provider = create_provider()
        dispatch = await provider.dispatch(
            audience=str(data.get("student_ref_id", "")),
            title=title,
            body=body,
        )
        logger.info(
            "billing.notification event_id=%s type=%s audience=%s "
            "provider=%s status=%s",
            event_id,
            etype,
            dispatch.audience,
            dispatch.provider,
            dispatch.status,
        )
        notified.append(event_id)

    return {"notified": len(notified), "skipped": skipped, "notifications": notified}
