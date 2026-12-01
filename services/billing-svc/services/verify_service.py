"""Verify payment business logic (P-4.7, QA-05).

Pure functions — no DB access. The router owns the transaction and the
Event Grid publish; this module owns the balance/status math so it can be
unit-tested without a database.

Domain rules (is295.pdf, QA-05):
  * ``Verified`` decrements the ledger ``balance`` by ``amount_paid``
    (NUMERIC(10,2), floored at 0) and sets ``ledger_status`` to
    ``Partially Paid`` (balance still > 0) or ``Paid`` (balance == 0).
  * ``Rejected`` leaves the balance and status untouched.
  * Re-verifying an already-verified payment is a 409 (idempotent guard) —
    enforced by the router.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

Decision = Literal["Verified", "Rejected"]

_PAID = "Paid"
_PARTIAL = "Partially Paid"
_TWO_DP = Decimal("0.01")


def _q2(value: Decimal) -> Decimal:
    """Quantize to 2 decimal places (NUMERIC(10,2) precision)."""
    return value.quantize(_TWO_DP, rounding=ROUND_HALF_UP)


def compute_balance_after(
    current_balance: Decimal,
    current_status: str,
    amount_paid: Decimal,
    decision: Decision,
) -> tuple[Decimal, str]:
    """Return ``(new_balance, new_ledger_status)`` after applying ``decision``.

    - ``Verified``: ``new_balance = max(0, current_balance - amount_paid)``
      (2 dp); status becomes ``Paid`` when the balance reaches 0, else
      ``Partially Paid``.
    - ``Rejected``: balance and status are returned unchanged.
    """
    if decision == "Rejected":
        return current_balance, current_status
    new_balance = current_balance - amount_paid
    if new_balance < 0:
        new_balance = Decimal("0.00")
    new_balance = _q2(new_balance)
    new_status = _PAID if new_balance == 0 else _PARTIAL
    return new_balance, new_status