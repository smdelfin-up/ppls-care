"""QA-06 — Cash-flow aggregation test (P-9.6).

Verifies the cash-flow endpoint of the billing service:

    GET /v1/billing/cashflow?from=&to=

The endpoint (``routers/cashflow.py``) is gated by ``require_role`` to
``principal`` / ``admin_finance`` and returns the raw ``CashFlowOut``
(no envelope, like QA-04's ledger read):

* ``collections`` = SUM(amount_paid) over ``billing.payments`` with
  ``verification_sts = 'Verified'`` and ``paid_at`` in the window
  (``paid_at >= from`` and ``paid_at < to + 1 day``) — Pending/Rejected
  payments never count;
* ``expenses`` = SUM(amount) over ``billing.expenses`` with
  ``expense_date`` in the window (inclusive on both ends);
* ``cashflow`` = collections − expenses (NUMERIC(10,2) precision,
  serialized as strings);
* a reversed ``from``/``to`` pair is normalized (swapped) — the response
  echoes the normalized window;
* a missing window → 422, a wrong role → 403, no token → 401.

Data seeding
------------
The cash-flow endpoint is read-only (payments are written by the verify
endpoint, expenses by expense entry), so the module-scoped
``cashflow_data`` fixture seeds the minimum row chain directly into
Postgres (``billing.fee_schedules`` -> ``admissions.guardians`` ->
``admissions.students`` -> ``billing.student_ledgers`` -> three
``billing.payments`` + two ``billing.expenses``) and cleans it up
afterwards, mirroring QA-04/05.

Seeded facts (unique per run):

* one ``Verified`` payment of 1 500.00 with ``paid_at`` inside the
  Feb 2026 window;
* one ``Verified`` payment of 2 500.00 with ``paid_at`` inside the
  Mar 2026 window;
* one ``Pending`` payment of 999.00 with ``paid_at`` inside the Feb 2026
  window (must NOT count toward collections);
* one expense of 300.00 with ``expense_date`` inside the Feb 2026 window;
* one expense of 400.00 with ``expense_date`` inside the Mar 2026 window.

Expected totals:

* Feb 2026 (2026-02-01 .. 2026-02-28): collections 1 500.00, expenses
  300.00, cashflow 1 200.00;
* Mar 2026 (2026-03-01 .. 2026-03-31): collections 2 500.00, expenses
  400.00, cashflow 2 100.00;
* an empty window (Jan 2025): 0.00 / 0.00 / 0.00.

**Run:** ``pytest tests/qa/test_qa06_cashflow.py -v`` (billing-svc must be
reachable at ``PPLS_BILLING_URL``, default ``http://127.0.0.1:8001``;
``PPLS_QA_REQUIRE_LIVE=1`` turns skips into failures).
"""

from __future__ import annotations

import asyncio
import os
import socket
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from urllib.parse import urlparse

import httpx
import jwt
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

BASE_URL = os.environ.get("PPLS_BILLING_URL", "http://127.0.0.1:8001")
REQUIRE_LIVE = os.environ.get("PPLS_QA_REQUIRE_LIVE") == "1"
JWT_AUDIENCE = os.environ.get("JWT_AUDIENCE", "ppls-care")

_HOST = urlparse(BASE_URL).hostname or "127.0.0.1"
_PORT = urlparse(BASE_URL).port or 8001

CASHFLOW_PATH = "/v1/billing/cashflow"

# Seeded billing facts (kept consistent with verify_p47.py):
# tuition 12,000.00 at 0% sibling discount -> total_due 12,000.00; two
# Verified payments (1,500.00 + 2,500.00) -> balance 6,000.00, "Partially Paid".
SCHOOL_YEAR = "2026-2027"
TUITION = Decimal("12000.00")
DISC = Decimal("0.00")
TOTAL_DUE = Decimal("12000.00")
BALANCE = Decimal("6000.00")

PAID_IN_FEB = Decimal("1500.00")
PAID_IN_MAR = Decimal("2500.00")
PAID_PENDING = Decimal("999.00")
EXPENSE_IN_FEB = Decimal("300.00")
EXPENSE_IN_MAR = Decimal("400.00")

# Pinned to noon UTC so the window membership is deterministic across any
# session timezone (a UTC-midnight value could shift a day in far TZs).
PAID_AT_FEB = datetime(2026, 2, 10, 12, 0, 0, tzinfo=UTC)
PAID_AT_MAR = datetime(2026, 3, 15, 12, 0, 0, tzinfo=UTC)
PAID_AT_PENDING = datetime(2026, 2, 12, 12, 0, 0, tzinfo=UTC)
EXPENSE_DATE_FEB = date(2026, 2, 5)
EXPENSE_DATE_MAR = date(2026, 3, 20)

# Window 1: February 2026 — one Verified payment (1 500.00) + one Pending
# payment (999.00, must not count) + one expense (300.00).
FEB_FROM = "2026-02-01"
FEB_TO = "2026-02-28"
FEB_COLLECTIONS = "1500.00"
FEB_EXPENSES = "300.00"
FEB_CASHFLOW = "1200.00"

# Window 2: March 2026 — one Verified payment (2 500.00) + one expense
# (400.00).
MAR_FROM = "2026-03-01"
MAR_TO = "2026-03-31"
MAR_COLLECTIONS = "2500.00"
MAR_EXPENSES = "400.00"
MAR_CASHFLOW = "2100.00"

# Empty window (no seeded rows anywhere near Jan 2025).
EMPTY_FROM = "2025-01-01"
EMPTY_TO = "2025-01-31"


def make_jwt(role: str) -> str:
    """Mint a locally-signed JWT for the given role.

    ``get_current_user`` decodes with ``verify_signature=False`` (the gateway
    verifies signatures upstream), checking only ``aud``/``exp``/``roles`` —
    so a locally signed token is sufficient for the live test.
    """
    return jwt.encode(
        {
            "aud": JWT_AUDIENCE,
            "roles": [role],
            "oid": str(uuid.uuid4()),
            "exp": int(datetime.now(UTC).timestamp()) + 3600,
        },
        "qa06-test-signing-key",
        algorithm="HS256",
    )


def make_auth_headers(role: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {make_jwt(role)}"}


def _reachable() -> bool:
    with socket.socket() as sock:
        sock.settimeout(1.0)
        return sock.connect_ex((_HOST, _PORT)) == 0


@pytest.fixture(scope="module")
def _require_billing_svc():
    """Fail in CI (PPLS_QA_REQUIRE_LIVE=1) or skip locally when unreachable."""
    if not _reachable():
        if REQUIRE_LIVE:
            pytest.fail(f"billing-svc not reachable on {BASE_URL} (required in CI)")
        pytest.skip(f"billing-svc not reachable on {BASE_URL} (start the service)")


@pytest.fixture(scope="module")
def cashflow_data(_require_billing_svc):
    """Seed the payments + expenses rows the windowing tests assert on.

    Yields a dict of the seeded ids and cleans the rows up afterwards
    (reverse FK order), so the run leaves no trace.
    """
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        if REQUIRE_LIVE:
            pytest.fail("DATABASE_URL not set (required in CI)")
        pytest.skip("DATABASE_URL not set (start Postgres)")

    level_name = f"QA06-{uuid.uuid4().hex[:8]}"
    owner_oid = f"qa06-owner-{uuid.uuid4().hex}"

    async def _setup() -> dict:
        engine = create_async_engine(database_url)
        async with engine.begin() as conn:
            fee_id = (
                await conn.execute(
                    text(
                        "INSERT INTO billing.fee_schedules "
                        "(school_year, level_name, tuition_amount, sibling_disc_pct) "
                        "VALUES (:y, :l, :t, :d) RETURNING fee_id"
                    ),
                    {"y": SCHOOL_YEAR, "l": level_name, "t": TUITION, "d": DISC},
                )
            ).scalar_one()
            guardian_id = (
                await conn.execute(
                    text(
                        "INSERT INTO admissions.guardians "
                        "(entra_user_id, full_name, mobile_no, email) "
                        "VALUES (:e, :f, :m, :em) RETURNING guardian_id"
                    ),
                    {
                        "e": owner_oid,
                        "f": "QA06 Owner Parent",
                        "m": "09170000006",
                        "em": "qa06.owner@example.com",
                    },
                )
            ).scalar_one()
            student_id = (
                await conn.execute(
                    text(
                        "INSERT INTO admissions.students "
                        "(guardian_id, full_name, dob, level_enrolled, enrollment_status) "
                        "VALUES (:g, :fn, :dob, :lvl, 'Active') RETURNING student_id"
                    ),
                    {
                        "g": guardian_id,
                        "fn": "QA06 Child",
                        "dob": date(2018, 6, 1),
                        "lvl": level_name,
                    },
                )
            ).scalar_one()
            ledger_id = (
                await conn.execute(
                    text(
                        "INSERT INTO billing.student_ledgers "
                        "(student_ref_id, fee_id, total_due, balance, ledger_status) "
                        "VALUES (:sid, :fid, :td, :bal, 'Partially Paid') "
                        "RETURNING ledger_id"
                    ),
                    {
                        "sid": student_id,
                        "fid": fee_id,
                        "td": TOTAL_DUE,
                        "bal": BALANCE,
                    },
                )
            ).scalar_one()
            payment_feb = (
                await conn.execute(
                    text(
                        "INSERT INTO billing.payments "
                        "(ledger_id, amount_paid, payment_channel, reference_no, "
                        "verification_sts, paid_at) "
                        "VALUES (:lid, :amt, 'GCash', :ref, 'Verified', :paid_at) "
                        "RETURNING payment_id"
                    ),
                    {
                        "lid": ledger_id,
                        "amt": PAID_IN_FEB,
                        "ref": f"QA06-{uuid.uuid4().hex[:8]}",
                        "paid_at": PAID_AT_FEB,
                    },
                )
            ).scalar_one()
            payment_mar = (
                await conn.execute(
                    text(
                        "INSERT INTO billing.payments "
                        "(ledger_id, amount_paid, payment_channel, reference_no, "
                        "verification_sts, paid_at) "
                        "VALUES (:lid, :amt, 'GCash', :ref, 'Verified', :paid_at) "
                        "RETURNING payment_id"
                    ),
                    {
                        "lid": ledger_id,
                        "amt": PAID_IN_MAR,
                        "ref": f"QA06-{uuid.uuid4().hex[:8]}",
                        "paid_at": PAID_AT_MAR,
                    },
                )
            ).scalar_one()
            payment_pending = (
                await conn.execute(
                    text(
                        "INSERT INTO billing.payments "
                        "(ledger_id, amount_paid, payment_channel, reference_no, "
                        "verification_sts, paid_at) "
                        "VALUES (:lid, :amt, 'GCash', :ref, 'Pending', :paid_at) "
                        "RETURNING payment_id"
                    ),
                    {
                        "lid": ledger_id,
                        "amt": PAID_PENDING,
                        "ref": f"QA06-{uuid.uuid4().hex[:8]}",
                        "paid_at": PAID_AT_PENDING,
                    },
                )
            ).scalar_one()
            expense_feb = (
                await conn.execute(
                    text(
                        "INSERT INTO billing.expenses "
                        "(category, description, amount, expense_date, recorded_by) "
                        "VALUES ('Utilities', :desc, :amt, :d, :by) "
                        "RETURNING expense_id"
                    ),
                    {
                        "desc": f"QA06 utilities {uuid.uuid4().hex[:8]}",
                        "amt": EXPENSE_IN_FEB,
                        "d": EXPENSE_DATE_FEB,
                        "by": "qa06-test",
                    },
                )
            ).scalar_one()
            expense_mar = (
                await conn.execute(
                    text(
                        "INSERT INTO billing.expenses "
                        "(category, description, amount, expense_date, recorded_by) "
                        "VALUES ('Utilities', :desc, :amt, :d, :by) "
                        "RETURNING expense_id"
                    ),
                    {
                        "desc": f"QA06 utilities {uuid.uuid4().hex[:8]}",
                        "amt": EXPENSE_IN_MAR,
                        "d": EXPENSE_DATE_MAR,
                        "by": "qa06-test",
                    },
                )
            ).scalar_one()
        await engine.dispose()
        return {
            "fee_id": fee_id,
            "guardian_id": guardian_id,
            "student_id": student_id,
            "ledger_id": ledger_id,
            "payment_feb": payment_feb,
            "payment_mar": payment_mar,
            "payment_pending": payment_pending,
            "expense_feb": expense_feb,
            "expense_mar": expense_mar,
        }

    seeded = asyncio.run(_setup())
    yield seeded

    async def _teardown() -> None:
        engine = create_async_engine(database_url)
        async with engine.begin() as conn:
            # Order respects FKs: expenses (no FK) + payments -> ledgers ->
            # fee; students -> guardian.
            await conn.execute(
                text("DELETE FROM billing.expenses WHERE expense_id IN (:a, :b)"),
                {"a": seeded["expense_feb"], "b": seeded["expense_mar"]},
            )
            await conn.execute(
                text("DELETE FROM billing.payments WHERE payment_id IN (:a, :b, :c)"),
                {
                    "a": seeded["payment_feb"],
                    "b": seeded["payment_mar"],
                    "c": seeded["payment_pending"],
                },
            )
            await conn.execute(
                text("DELETE FROM billing.student_ledgers WHERE ledger_id = :id"),
                {"id": seeded["ledger_id"]},
            )
            await conn.execute(
                text("DELETE FROM billing.fee_schedules WHERE fee_id = :id"),
                {"id": seeded["fee_id"]},
            )
            await conn.execute(
                text("DELETE FROM admissions.students WHERE student_id = :id"),
                {"id": seeded["student_id"]},
            )
            await conn.execute(
                text("DELETE FROM admissions.guardians WHERE guardian_id = :id"),
                {"id": seeded["guardian_id"]},
            )
        await engine.dispose()

    asyncio.run(_teardown())


def test_healthz(_require_billing_svc) -> None:
    """The billing service is up and serving the liveness probe."""
    r = httpx.get(f"{BASE_URL}/healthz", timeout=10)
    assert r.status_code == 200
    # billing-svc has no envelope: /healthz is a bare status object.
    assert r.json().get("status") == "ok"


def test_cashflow_requires_authentication(_require_billing_svc) -> None:
    """No bearer token → 401 (before any window validation)."""
    r = httpx.get(
        f"{BASE_URL}{CASHFLOW_PATH}",
        params={"from": FEB_FROM, "to": FEB_TO},
        timeout=10,
    )
    assert r.status_code == 401


def test_cashflow_forbidden_for_wrong_role(_require_billing_svc) -> None:
    """Teacher is not in the RBAC matrix for cash_flow → 403."""
    r = httpx.get(
        f"{BASE_URL}{CASHFLOW_PATH}",
        params={"from": FEB_FROM, "to": FEB_TO},
        headers=make_auth_headers("teacher"),
        timeout=10,
    )
    assert r.status_code == 403


def test_cashflow_missing_window_returns_422(_require_billing_svc) -> None:
    """A staff user without the from/to window → 422 validation error."""
    r = httpx.get(
        f"{BASE_URL}{CASHFLOW_PATH}",
        headers=make_auth_headers("principal"),
        timeout=10,
    )
    assert r.status_code == 422


def test_cashflow_feb_window(cashflow_data) -> None:
    """Feb 2026: collections = the one Verified payment (the Pending payment
    in the same window is excluded), expenses = the one Feb expense,
    cashflow = the difference."""
    r = httpx.get(
        f"{BASE_URL}{CASHFLOW_PATH}",
        params={"from": FEB_FROM, "to": FEB_TO},
        headers=make_auth_headers("principal"),
        timeout=10,
    )
    assert r.status_code == 200
    body = r.json()
    assert body["from_date"] == FEB_FROM
    assert body["to_date"] == FEB_TO
    assert body["collections"] == FEB_COLLECTIONS
    assert body["expenses"] == FEB_EXPENSES
    assert body["cashflow"] == FEB_CASHFLOW


def test_cashflow_mar_window(cashflow_data) -> None:
    """Mar 2026: the Mar Verified payment + the Mar expense (Admin/Finance
    is the other allowed role)."""
    r = httpx.get(
        f"{BASE_URL}{CASHFLOW_PATH}",
        params={"from": MAR_FROM, "to": MAR_TO},
        headers=make_auth_headers("admin_finance"),
        timeout=10,
    )
    assert r.status_code == 200
    body = r.json()
    assert body["from_date"] == MAR_FROM
    assert body["to_date"] == MAR_TO
    assert body["collections"] == MAR_COLLECTIONS
    assert body["expenses"] == MAR_EXPENSES
    assert body["cashflow"] == MAR_CASHFLOW


def test_cashflow_reversed_window_is_normalized(cashflow_data) -> None:
    """A from > to pair is swapped, not an error — the response echoes the
    normalized window with the same totals as the forward Feb window."""
    r = httpx.get(
        f"{BASE_URL}{CASHFLOW_PATH}",
        params={"from": FEB_TO, "to": FEB_FROM},
        headers=make_auth_headers("principal"),
        timeout=10,
    )
    assert r.status_code == 200
    body = r.json()
    assert body["from_date"] == FEB_FROM
    assert body["to_date"] == FEB_TO
    assert body["collections"] == FEB_COLLECTIONS
    assert body["expenses"] == FEB_EXPENSES
    assert body["cashflow"] == FEB_CASHFLOW


def test_cashflow_empty_window_is_zero(cashflow_data) -> None:
    """A window with no seeded rows → all zeros (NUMERIC(10,2) strings)."""
    r = httpx.get(
        f"{BASE_URL}{CASHFLOW_PATH}",
        params={"from": EMPTY_FROM, "to": EMPTY_TO},
        headers=make_auth_headers("principal"),
        timeout=10,
    )
    assert r.status_code == 200
    body = r.json()
    assert body["collections"] == "0.00"
    assert body["expenses"] == "0.00"
    assert body["cashflow"] == "0.00"
