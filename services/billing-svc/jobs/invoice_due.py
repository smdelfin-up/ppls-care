"""InvoiceDue scheduler job (P-4.9).

Scans open / partially-paid student ledgers for upcoming/overdue
installments and emits ``billing.invoice.due`` Event Grid events (consumed
by engagement-svc in P-5.6 to send "installment due/overdue" reminders).
Ledgers past their due date are flagged ``ledger_status='Overdue'``.

Domain rule: the billing schema has no installments table — the ledger
balance itself is the outstanding installment, due at enrollment. The due
date is therefore ``student_ledgers.created_at::date``.

Runnability:
  * Azure Functions timer (Phase 7) POSTs to
    ``POST /v1/billing/jobs/invoice-due/run`` (see ``routers/invoice_due.py``).
  * :func:`run_invoice_due_scan` is directly testable with any
    ``AsyncSession`` and publisher (see ``verify_p49.py``).

Semantics:
  * Scan set: ``ledger_status IN ('Open', 'Partially Paid', 'Overdue')``
    and ``balance > 0`` (``Paid`` / zero-balance ledgers are skipped).
  * Overdue: ``due_date < now`` -> flag ``Overdue`` + emit event.
  * Upcoming: ``now <= due_date <= now + upcoming_days`` -> emit event,
    status untouched.
  * Already-``Overdue`` ledgers are re-emitted on every run (daily reminder
    semantics; the P-5.6 consumer is idempotent per event id).
  * Events are published only after the flagging transaction commits, so an
    event only ever fires for persisted data.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from ppls_core.events import EventGridPublisher
from ppls_core.logging import get_logger

logger = get_logger("billing-svc.jobs.invoice_due")

EVENT_TYPE = "billing.invoice.due"
DEFAULT_UPCOMING_DAYS = 30

_SCAN_SQL = """
    SELECT ledger_id, student_ref_id, created_at, balance, ledger_status
    FROM billing.student_ledgers
    WHERE ledger_status IN ('Open', 'Partially Paid', 'Overdue')
      AND balance > 0
    ORDER BY created_at
"""

_FLAG_SQL = """
    UPDATE billing.student_ledgers
    SET ledger_status = 'Overdue'
    WHERE ledger_id = :ledger_id AND ledger_status <> 'Overdue'
"""


async def run_invoice_due_scan(
    db: AsyncSession,
    event_grid: EventGridPublisher,
    now: date | None = None,
    upcoming_days: int = DEFAULT_UPCOMING_DAYS,
) -> dict[str, Any]:
    """Run the InvoiceDue scan: flag overdue ledgers and emit events.

    Owns its transaction (flagging commits before any event is published).
    ``now`` defaults to today (UTC) and is injectable for tests. Returns a
    JSON-serializable summary of the scan.
    """
    if now is None:
        now = datetime.now(timezone.utc).date()
    horizon = now + timedelta(days=upcoming_days)

    rows = (await db.execute(text(_SCAN_SQL))).all()

    overdue: list[tuple[object, dict[str, str]]] = []
    upcoming: list[dict[str, str]] = []
    for row in rows:
        due_date = row.created_at.date()
        if due_date < now:
            kind = "overdue"
        elif due_date <= horizon:
            kind = "upcoming"
        else:
            continue
        entry = {
            "ledger_id": str(row.ledger_id),
            "student_ref_id": str(row.student_ref_id),
            "due_date": due_date.isoformat(),
            "balance": str(row.balance),
        }
        if kind == "overdue":
            overdue.append((row.ledger_id, entry))
        else:
            upcoming.append(entry)

    for ledger_id, _entry in overdue:
        await db.execute(text(_FLAG_SQL), {"ledger_id": ledger_id})
    await db.commit()

    # Publish after commit so the event only fires for persisted data.
    for entry in [e for _id, e in overdue] + upcoming:
        await event_grid.publish(
            EVENT_TYPE,
            entry["ledger_id"],
            {
                "ledger_id": entry["ledger_id"],
                "student_ref_id": entry["student_ref_id"],
                "due_date": entry["due_date"],
                "balance": entry["balance"],
            },
        )

    logger.info(
        "invoice_due.scan now=%s scanned=%d overdue=%d upcoming=%d",
        now.isoformat(),
        len(rows),
        len(overdue),
        len(upcoming),
    )
    return {
        "now": now.isoformat(),
        "upcoming_days": upcoming_days,
        "scanned": len(rows),
        "overdue_flagged": [entry for _id, entry in overdue],
        "upcoming": upcoming,
        "events_emitted": len(overdue) + len(upcoming),
    }
