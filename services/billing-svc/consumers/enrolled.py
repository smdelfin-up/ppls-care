"""StudentEnrolled consumer (P-4.4).

Event Grid webhook that initializes a student ledger when a student is
enrolled. Azure Event Grid posts a JSON array of event objects; this handler
filters for ``admissions.student.enrolled`` and calls
:func:`services.ledger_service.initialize_ledger` for each.

Idempotency is enforced in the service layer: a re-delivered event for the same
``student_ref_id`` returns the existing ledger and inserts no duplicate row, so
the webhook is safe to retry.

In production the Event Grid subscription authenticates this endpoint with its
event key (``aeg-sas-key``); that guard is added with the infra work (Phase 7).
"""

from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from ppls_core.db import get_db

from services.ledger_service import initialize_ledger

router = APIRouter(prefix="/v1/billing/events", tags=["consumers"])

_STUDENT_ENROLLED = "admissions.student.enrolled"


@router.post("")
async def on_event_grid(
    request: Request,
    payload: list[dict[str, Any]],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict[str, Any]:
    """Handle an Event Grid batch: initialize a ledger per StudentEnrolled event.

    Returns a summary of how many ledgers were initialized and the processed
    student references. Always returns 200 so Event Grid does not retry events
    that were already applied (idempotent).
    """
    initialized: list[str] = []
    for event in payload:
        if event.get("type") != _STUDENT_ENROLLED:
            continue
        data = event.get("data", {})
        student_ref_id = UUID(data["student_id"])
        async with db.begin():
            await initialize_ledger(
                db,
                student_ref_id,
                level_enrolled=data["level_enrolled"],
                school_year=data["school_year"],
            )
        initialized.append(str(student_ref_id))

    return {"initialized": len(initialized), "student_ref_ids": initialized}
