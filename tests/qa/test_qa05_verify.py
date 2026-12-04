"""QA-05 — verify payment test (P-4.7).

Verifies the verify-payment endpoint of the billing service:

    PATCH /v1/billing/payments/{payment_id}/verify

The endpoint (``routers/verify.py``) is gated by ``require_role`` to
``principal`` / ``admin_finance``, then:

* returns **404** when the payment id does not exist;
* returns **409** when the payment is already ``Verified`` (idempotent guard);
* otherwise applies the decision (``Verified`` / ``Rejected``): on ``Verified``
  it decrements ``billing.student_ledgers.balance`` by ``amount_paid``
  (NUMERIC(10,2), floored at 0), sets ``ledger_status`` to ``Partially Paid``
  (balance still > 0) or ``Paid`` (balance == 0), and emits the
  ``billing.payment.verified`` Event Grid event.

Envelope difference vs QA-01/02/03
-----------------------------------
admissions-svc wraps every response in the PPLS-CARE envelope
(``{success, data, request_id}``). **billing-svc does not** — it returns the
raw response dict on 200 and FastAPI's default ``{"detail": "..."}`` on
401/403/404/409 (no custom exception handler is registered). ``/healthz``
returns ``{"status": "ok"}``. The assertions below match that shape.

Data seeding
------------
The verify endpoint has no public payment-creation path (payments are written
by the enrollment/receipt consumers). The fixture therefore seeds the minimum
row chain directly into Postgres (``billing.fee_schedules`` ->
``admissions.guardians`` -> ``admissions.students`` -> ``billing.student_ledgers``
-> one **Pending** ``billing.payments``) and cleans it up afterwards, mirroring
QA-04.

The ``billing.payment.verified`` event is observed by pointing the service's
Event Grid topic endpoint at a mock (this module starts it on
``PPLS_MOCK_EVENTGRID_PORT``) that records every published batch, so the test
can assert on the payload — mirroring QA-02.
"""
from __future__ import annotations

import asyncio
import json
import os
import socket
import threading
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

import jwt
import pytest
import requests
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

BASE_URL = os.environ.get("PPLS_BILLING_URL", "http://127.0.0.1:8001")
REQUIRE_LIVE = os.environ.get("PPLS_QA_REQUIRE_LIVE") == "1"
MOCK_PORT = int(os.environ.get("PPLS_MOCK_EVENTGRID_PORT", "9000"))
JWT_AUDIENCE = os.environ.get("JWT_AUDIENCE", "ppls-care")

_HOST = urlparse(BASE_URL).hostname or "127.0.0.1"
_PORT = urlparse(BASE_URL).port or 8001

VERIFY_PATH = "/v1/billing/payments/{payment_id}/verify"

# Seeded billing facts (kept consistent with QA-04 / verify_p47.py):
# tuition 12,000.00 at 15% sibling discount -> total_due 10,200.00; the ledger
# starts at balance 8,200.00 ("Partially Paid") with one Pending payment of
# 2,000.00. Verifying it -> balance 6,200.00, still "Partially Paid".
SCHOOL_YEAR = "2026-2027"
TUITION = Decimal("12000.00")
DISC = Decimal("15.00")
TOTAL_DUE = Decimal("10200.00")
PAID = Decimal("2000.00")
START_BALANCE = Decimal("8200.00")
EXPECTED_BALANCE = Decimal("6200.00")
# Pinned to noon UTC so paid_at is deterministic across any session timezone.
PAID_AT = datetime(2026, 1, 15, 12, 0, 0, tzinfo=timezone.utc)



# --- Mock Event Grid topic endpoint (records published event batches). ---
CAPTURED_EVENTS: list = []
_CAPTURE_LOCK = threading.Lock()


class _EGHandler(BaseHTTPRequestHandler):
    """Accepts the Event Grid topic POST (a single-event batch) and records it."""

    def do_POST(self):  # noqa: N802 (http.server API)
        length = int(self.headers.get("Content-Length", 0))
        batch = json.loads(self.rfile.read(length))
        with _CAPTURE_LOCK:
            CAPTURED_EVENTS.extend(batch)
        self.send_response(202)
        self.end_headers()

    def log_message(self, *args):  # silence request logging
        pass


@pytest.fixture(scope="module", autouse=True)
def _mock_eventgrid():
    """Serve the mock Event Grid topic endpoint the service publishes to.

    ``qa.yml`` sets the service's ``EVENTGRID_TOPIC_ENDPOINT`` to
    ``http://127.0.0.1:<MOCK_PORT>``, so the ``billing.payment.verified`` event
    emitted on verify is captured here for assertion.
    """
    server = ThreadingHTTPServer(("127.0.0.1", MOCK_PORT), _EGHandler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield
    server.shutdown()


def make_jwt(role: str, oid: str | None = None) -> str:
    """Mint a locally-signed JWT for the given role.

    ``get_current_user`` decodes with ``verify_signature=False`` (the gateway
    verifies signatures upstream), checking only ``aud``/``exp``/``roles`` — so
    a locally signed token is sufficient for the live test. ``oid`` is the
    Entra user id recorded as ``verified_by``; pass it explicitly to assert on
    it.
    """
    return jwt.encode(
        {
            "aud": JWT_AUDIENCE,
            "roles": [role],
            "oid": oid or str(uuid.uuid4()),
            "exp": int(datetime.now(timezone.utc).timestamp()) + 3600,
        },
        "qa05-test-signing-key",
        algorithm="HS256",
    )


def make_auth_headers(role: str, oid: str | None = None) -> dict[str, str]:
    return {"Authorization": f"Bearer {make_jwt(role, oid)}"}


def _reachable() -> bool:
    with socket.socket() as sock:
        sock.settimeout(1.0)
        return sock.connect_ex((_HOST, _PORT)) == 0


@pytest.fixture(autouse=True)
def _require_billing_svc():
    """Fail in CI (PPLS_QA_REQUIRE_LIVE=1) or skip locally when unreachable."""
    if not _reachable():
        if REQUIRE_LIVE:
            pytest.fail(f"billing-svc not reachable on {BASE_URL} (required in CI)")
        pytest.skip(f"billing-svc not reachable on {BASE_URL} (start the service)")


def _ledger_row(ledger_id: uuid.UUID) -> tuple[Decimal, str]:
    """Read ``(balance, ledger_status)`` for the ledger straight from Postgres."""
    database_url = os.environ["DATABASE_URL"]

    async def _run() -> tuple[Decimal, str]:
        engine = create_async_engine(database_url)
        async with engine.begin() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT balance, ledger_status "
                        "FROM billing.student_ledgers WHERE ledger_id = :id"
                    ),
                    {"id": ledger_id},
                )
            ).one()
        await engine.dispose()
        return row[0], row[1]

    return asyncio.run(_run())



@pytest.fixture(scope="module")
def payment():
    """Seed a fee schedule + guardian + student + ledger + one **Pending**
    payment directly into Postgres so the verify endpoint has a row to act on.

    Yields a dict of the seeded ids and cleans the rows up afterwards.
    """
    if not _reachable():
        if REQUIRE_LIVE:
            pytest.fail(f"billing-svc not reachable on {BASE_URL} (required in CI)")
        pytest.skip(f"billing-svc not reachable on {BASE_URL} (start the service)")
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        if REQUIRE_LIVE:
            pytest.fail("DATABASE_URL not set (required in CI)")
        pytest.skip("DATABASE_URL not set (start Postgres)")

    level_name = f"QA05-{uuid.uuid4().hex[:8]}"
    owner_oid = f"qa05-owner-{uuid.uuid4().hex}"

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
                        "f": "QA05 Owner Parent",
                        "m": "09170000005",
                        "em": "qa05.owner@example.com",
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
                        "fn": "QA05 Child",
                        "dob": date(2018, 5, 1),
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
                        "bal": START_BALANCE,
                    },
                )
            ).scalar_one()
            payment_id = (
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
                        "amt": PAID,
                        "ref": f"QA05-{uuid.uuid4().hex[:8]}",
                        "paid_at": PAID_AT,
                    },
                )
            ).scalar_one()
        await engine.dispose()
        return {
            "fee_id": fee_id,
            "guardian_id": guardian_id,
            "student_id": student_id,
            "ledger_id": ledger_id,
            "payment_id": payment_id,
            "owner_oid": owner_oid,
            "level_name": level_name,
        }

    seeded = asyncio.run(_setup())
    yield seeded

    async def _teardown() -> None:
        engine = create_async_engine(database_url)
        async with engine.begin() as conn:
            # Order respects FKs: payments -> ledgers -> fee; students -> guardian.
            await conn.execute(
                text("DELETE FROM billing.payments WHERE payment_id = :id"),
                {"id": seeded["payment_id"]},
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


def test_healthz() -> None:
    """The billing service is up and serving the liveness probe."""
    r = requests.get(f"{BASE_URL}/healthz", timeout=10)
    assert r.status_code == 200
    # billing-svc has no envelope: /healthz is a bare status object.
    assert r.json() == {"status": "ok"}


def test_verify_requires_authentication() -> None:
    """No Bearer token -> 401 (auth runs before the payment lookup)."""
    r = requests.patch(
        f"{BASE_URL}{VERIFY_PATH.format(payment_id=uuid.uuid4())}",
        json={"decision": "Verified"},
        timeout=10,
    )
    assert r.status_code == 401
    assert "missing bearer token" in r.json()["detail"].lower()


def test_verify_forbidden_for_wrong_role() -> None:
    """A teacher (not in the allowed roles) is denied -> 403.

    ``require_role`` is a router dependency, so it rejects before the payment
    lookup; a fresh UUID is used to prove the 403 is role-based, not data-based.
    """
    r = requests.patch(
        f"{BASE_URL}{VERIFY_PATH.format(payment_id=uuid.uuid4())}",
        json={"decision": "Verified"},
        headers=make_auth_headers("teacher"),
        timeout=10,
    )
    assert r.status_code == 403
    assert r.json()["detail"] == "forbidden"


def test_verify_missing_returns_404() -> None:
    """A valid principal token but an unknown payment id -> 404."""
    r = requests.patch(
        f"{BASE_URL}{VERIFY_PATH.format(payment_id=uuid.uuid4())}",
        json={"decision": "Verified"},
        headers=make_auth_headers("principal"),
        timeout=10,
    )
    assert r.status_code == 404
    assert "payment not found" in r.json()["detail"].lower()


def test_verify_pending_payment_reduces_balance(payment: dict) -> None:
    """QA-05 core: verifying a Pending payment -> 200, balance decremented.

    The ledger starts at balance 8,200.00 ("Partially Paid"); a Verified
    payment of 2,000.00 decrements it to 6,200.00 (NUMERIC(10,2), floored at
    0) and leaves it "Partially Paid". The response is a bare dict (no
    envelope), and the DB row is updated in the same transaction.
    """
    r = requests.patch(
        f"{BASE_URL}{VERIFY_PATH.format(payment_id=payment['payment_id'])}",
        json={"decision": "Verified"},
        headers=make_auth_headers("principal", oid=payment["owner_oid"]),
        timeout=10,
    )
    assert r.status_code == 200, r.text
    body = r.json()

    # Bare response dict (billing-svc has no envelope).
    assert body["payment_id"] == str(payment["payment_id"])
    assert body["verification_sts"] == "Verified"
    assert body["verified_by"] == payment["owner_oid"]
    assert body["ledger_status"] == "Partially Paid"
    # NUMERIC(10,2) is serialized as a string.
    assert body["balance"] == str(EXPECTED_BALANCE)

    # The DB row reflects the same change (same transaction as the response).
    balance, status = _ledger_row(payment["ledger_id"])
    assert balance == EXPECTED_BALANCE
    assert status == "Partially Paid"


def test_verify_emits_payment_verified_event(payment: dict) -> None:
    """QA-05: the Verified payment emits billing.payment.verified w/ payload.

    The event is observed via the mock Event Grid topic endpoint (module
    fixture). It is published after the commit, so by the time the verify
    PATCH returns it is already captured.
    """
    with _CAPTURE_LOCK:
        events = [
            e
            for e in CAPTURED_EVENTS
            if e.get("data", {}).get("payment_id") == str(payment["payment_id"])
        ]
    assert events, "no billing.payment.verified event captured"
    event = events[-1]
    assert event["type"] == "billing.payment.verified"
    assert event["subject"] == str(payment["payment_id"])
    data = event["data"]
    assert data["payment_id"] == str(payment["payment_id"])
    assert data["ledger_id"] == str(payment["ledger_id"])
    assert data["student_ref_id"] == str(payment["student_id"])
    assert data["decision"] == "Verified"
    assert data["amount_paid"] == str(PAID)
    assert data["balance"] == str(EXPECTED_BALANCE)
    assert data["ledger_status"] == "Partially Paid"
    assert data["verified_by"] == payment["owner_oid"]


def test_verify_reverify_returns_409(payment: dict) -> None:
    """QA-05: re-verifying an already-Verified payment -> 409 (idempotent)."""
    r = requests.patch(
        f"{BASE_URL}{VERIFY_PATH.format(payment_id=payment['payment_id'])}",
        json={"decision": "Verified"},
        headers=make_auth_headers("principal", oid=payment["owner_oid"]),
        timeout=10,
    )
    assert r.status_code == 409
    assert "already verified" in r.json()["detail"].lower()