"""QA-04 — Ledger read test (P-9.4).

Verifies the ledger read endpoints of the billing service:

    GET /v1/billing/ledgers/{student_id}
    GET /v1/billing/ledgers/me   (parent's own child ledger(s), no UUID input)
    GET /v1/billing/ledgers/students  (My Ledger roster: all students for
    staff, own children for parents — feeds the Current/Previous tables)

The endpoint (``routers/ledgers.py``) is gated by ``require_role`` to
``principal`` / ``admin_finance`` / ``enrolled_parent``, then:

* returns **404** when the student has no ``billing.student_ledgers`` row
  (checked *first*, before any owner check);
* returns **403** for an Enrolled Parent whose JWT ``oid`` is not a guardian
  of the student (owner-only read — the cross-schema join
  ``admissions.students.guardian_id -> admissions.guardians.entra_user_id``);
* otherwise returns **200** with the ``LedgerOut``: ``total_due`` /
  ``balance`` / ``ledger_status`` plus ``installments`` (one ``Paid`` row per
  Verified payment, plus a trailing ``Unpaid`` row equal to the balance).

Envelope difference vs QA-01/02/03
-----------------------------------
admissions-svc wraps every response in the PPLS-CARE envelope
(``{success, data, request_id}``). **billing-svc does not** — it returns the
raw ``LedgerOut`` on 200 and FastAPI's default ``{"detail": "..."}`` on
401/403/404 (no custom exception handler is registered). ``/healthz`` returns
``{"status": "ok"}``. The assertions below match that shape.

Data seeding
------------
The ledger endpoint has no public creation path (the ledger row is written by
the enrollment consumer). The fixture therefore seeds the minimum row chain
directly into Postgres (``billing.fee_schedules`` -> ``admissions.guardians``
-> ``admissions.students`` -> ``billing.student_ledgers`` -> one Verified
``billing.payments``) and cleans it up afterwards, mirroring QA-03.
"""
from __future__ import annotations

import asyncio
import os
import socket
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from urllib.parse import urlparse

import jwt
import pytest
import requests
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

BASE_URL = os.environ.get("PPLS_BILLING_URL", "http://127.0.0.1:8001")
REQUIRE_LIVE = os.environ.get("PPLS_QA_REQUIRE_LIVE") == "1"
JWT_AUDIENCE = os.environ.get("JWT_AUDIENCE", "ppls-care")

_HOST = urlparse(BASE_URL).hostname or "127.0.0.1"
_PORT = urlparse(BASE_URL).port or 8001

LEDGER_PATH = "/v1/billing/ledgers/{student_id}"
ME_PATH = "/v1/billing/ledgers/me"
STUDENTS_PATH = "/v1/billing/ledgers/students"

# Seeded billing facts (kept consistent with verify_p47.py):
# tuition 12,000.00 at 15% sibling discount -> total_due 10,200.00; one
# Verified payment of 2,000.00 -> balance 8,200.00, "Partially Paid".
SCHOOL_YEAR = "2026-2027"
TUITION = Decimal("12000.00")
DISC = Decimal("15.00")
TOTAL_DUE = Decimal("10200.00")
PAID = Decimal("2000.00")
BALANCE = Decimal("8200.00")
# Pinned to noon UTC so the Paid installment's due_date is deterministic across
# any session timezone (a UTC-midnight value could shift a day in far TZs).
PAID_AT = datetime(2026, 1, 15, 12, 0, 0, tzinfo=UTC)


def make_jwt(role: str, oid: str | None = None) -> str:
    """Mint a locally-signed JWT for the given role.

    ``get_current_user`` decodes with ``verify_signature=False`` (the gateway
    verifies signatures upstream), checking only ``aud``/``exp``/``roles`` —
    so a locally signed token is sufficient for the live test. ``oid`` is the
    Entra user id the endpoint's owner check compares against the student's
    guardian; pass it explicitly for the parent cases.
    """
    return jwt.encode(
        {
            "aud": JWT_AUDIENCE,
            "roles": [role],
            "oid": oid or str(uuid.uuid4()),
            "exp": int(datetime.now(UTC).timestamp()) + 3600,
        },
        "qa04-test-signing-key",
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


@pytest.fixture(scope="module")
def ledger():
    """Seed a fee schedule + guardian + student + ledger + one Verified payment
    directly into Postgres so the ledger endpoint has a row to read.

    Yields a dict of the seeded ids/oids (and the unique level name) and
    cleans the rows up afterwards.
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

    level_name = f"QA04-{uuid.uuid4().hex[:8]}"
    owner_oid = f"qa04-owner-{uuid.uuid4().hex}"
    non_owner_oid = f"qa04-other-{uuid.uuid4().hex}"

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
                        "f": "QA04 Owner Parent",
                        "m": "09170000004",
                        "em": "qa04.owner@example.com",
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
                        "fn": "QA04 Child",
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
                        "bal": BALANCE,
                    },
                )
            ).scalar_one()
            payment_id = (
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
                        "amt": PAID,
                        "ref": f"QA04-{uuid.uuid4().hex[:8]}",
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
            "non_owner_oid": non_owner_oid,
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


def test_ledger_requires_authentication() -> None:
    """No Bearer token -> 401 (auth runs before the DB lookup)."""
    r = requests.get(
        f"{BASE_URL}{LEDGER_PATH.format(student_id=uuid.uuid4())}",
        timeout=10,
    )
    assert r.status_code == 401
    assert "missing bearer token" in r.json()["detail"].lower()


def test_ledger_forbidden_for_wrong_role() -> None:
    """A teacher (not in the allowed roles) is denied -> 403.

    ``require_role`` is a router dependency, so it rejects before the ledger
    lookup; a fresh UUID is used to prove the 403 is role-based, not data-based.
    """
    r = requests.get(
        f"{BASE_URL}{LEDGER_PATH.format(student_id=uuid.uuid4())}",
        headers=make_auth_headers("teacher"),
        timeout=10,
    )
    assert r.status_code == 403
    assert r.json()["detail"] == "forbidden"


def test_ledger_forbidden_for_wrong_parent(ledger: dict) -> None:
    """An Enrolled Parent who is not the student's guardian -> 403 (owner-only)."""
    r = requests.get(
        f"{BASE_URL}{LEDGER_PATH.format(student_id=ledger['student_id'])}",
        headers=make_auth_headers("enrolled_parent", oid=ledger["non_owner_oid"]),
        timeout=10,
    )
    assert r.status_code == 403
    assert r.json()["detail"] == "forbidden"


def test_ledger_missing_returns_404() -> None:
    """A valid principal token but a student with no ledger row -> 404.

    The 404 check precedes the owner check, so even a staff role gets 404 for
    an unknown student.
    """
    r = requests.get(
        f"{BASE_URL}{LEDGER_PATH.format(student_id=uuid.uuid4())}",
        headers=make_auth_headers("principal"),
        timeout=10,
    )
    assert r.status_code == 404
    assert "ledger not found" in r.json()["detail"].lower()


def test_owner_parent_reads_own_ledger(ledger: dict) -> None:
    """The student's own parent (oid == guardian) gets 200 with the ledger."""
    r = requests.get(
        f"{BASE_URL}{LEDGER_PATH.format(student_id=ledger['student_id'])}",
        headers=make_auth_headers("enrolled_parent", oid=ledger["owner_oid"]),
        timeout=10,
    )
    assert r.status_code == 200, r.text
    body = r.json()

    # Identity + fee-schedule display fields.
    assert body["ledger_id"] == str(ledger["ledger_id"])
    assert body["student_ref_id"] == str(ledger["student_id"])
    assert body["school_year"] == SCHOOL_YEAR
    assert body["level_name"] == ledger["level_name"]
    assert Decimal(str(body["sibling_disc_pct"])) == DISC

    # Balance + status correct (core QA-04 acceptance).
    assert Decimal(str(body["total_due"])) == TOTAL_DUE
    assert Decimal(str(body["balance"])) == BALANCE
    assert body["ledger_status"] == "Partially Paid"

    # Installments: one Paid (the Verified payment) + one trailing Unpaid
    # equal to the balance; they sum to total_due.
    installments = body["installments"]
    assert len(installments) == 2
    paid = [i for i in installments if i["status"] == "Paid"]
    unpaid = [i for i in installments if i["status"] == "Unpaid"]
    assert len(paid) == 1 and len(unpaid) == 1
    assert Decimal(str(paid[0]["amount"])) == PAID
    assert paid[0]["due_date"] == "2026-01-15"
    assert Decimal(str(unpaid[0]["amount"])) == BALANCE
    assert sum(Decimal(str(i["amount"])) for i in installments) == TOTAL_DUE


def test_staff_reads_ledger(ledger: dict) -> None:
    """A Principal (staff) can read any student's ledger -> 200."""
    r = requests.get(
        f"{BASE_URL}{LEDGER_PATH.format(student_id=ledger['student_id'])}",
        headers=make_auth_headers("principal"),
        timeout=10,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert Decimal(str(body["balance"])) == BALANCE
    assert body["ledger_status"] == "Partially Paid"
    assert len(body["installments"]) == 2


# ---------------------------------------------------------------------------
# GET /v1/billing/ledgers/me — parent's own child ledger(s), no UUID input
# ---------------------------------------------------------------------------


def test_my_ledgers_requires_authentication() -> None:
    """No Bearer token -> 401 (auth runs before the guardian lookup)."""
    r = requests.get(f"{BASE_URL}{ME_PATH}", timeout=10)
    assert r.status_code == 401
    assert "missing bearer token" in r.json()["detail"].lower()


def test_my_ledgers_forbidden_for_staff_role() -> None:
    """Staff roles are not permitted on /me (they use the {studentId} lookup)."""
    r = requests.get(
        f"{BASE_URL}{ME_PATH}",
        headers=make_auth_headers("principal"),
        timeout=10,
    )
    assert r.status_code == 403
    assert r.json()["detail"] == "forbidden"


def test_owner_parent_reads_own_ledgers_via_me(ledger: dict) -> None:
    """The seeded parent's /me returns exactly their child's ledger — no UUID."""
    r = requests.get(
        f"{BASE_URL}{ME_PATH}",
        headers=make_auth_headers("enrolled_parent", oid=ledger["owner_oid"]),
        timeout=10,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert isinstance(body, list)
    assert len(body) == 1
    entry = body[0]
    assert entry["ledger_id"] == str(ledger["ledger_id"])
    assert entry["student_ref_id"] == str(ledger["student_id"])
    assert Decimal(str(entry["total_due"])) == TOTAL_DUE
    assert Decimal(str(entry["balance"])) == BALANCE
    assert entry["ledger_status"] == "Partially Paid"
    assert len(entry["installments"]) == 2


def test_non_owner_parent_gets_empty_list_via_me(ledger: dict) -> None:
    """A parent who guards no student gets 200 with an empty list (not 404)."""
    r = requests.get(
        f"{BASE_URL}{ME_PATH}",
        headers=make_auth_headers("enrolled_parent", oid=ledger["non_owner_oid"]),
        timeout=10,
    )
    assert r.status_code == 200, r.text
    assert r.json() == []


# ---------------------------------------------------------------------------
# GET /v1/billing/ledgers/students — My Ledger roster (Current/Previous tables)
# ---------------------------------------------------------------------------


def test_ledger_students_requires_authentication() -> None:
    """No Bearer token -> 401 (auth runs before the roster lookup)."""
    r = requests.get(f"{BASE_URL}{STUDENTS_PATH}", timeout=10)
    assert r.status_code == 401
    assert "missing bearer token" in r.json()["detail"].lower()


def test_ledger_students_forbidden_for_teacher() -> None:
    """A teacher (not in the allowed roles) is denied -> 403."""
    r = requests.get(
        f"{BASE_URL}{STUDENTS_PATH}",
        headers=make_auth_headers("teacher"),
        timeout=10,
    )
    assert r.status_code == 403
    assert r.json()["detail"] == "forbidden"


def test_staff_roster_includes_seeded_student(ledger: dict) -> None:
    """A Principal sees every student; the seeded row carries its ledger summary."""
    r = requests.get(
        f"{BASE_URL}{STUDENTS_PATH}",
        headers=make_auth_headers("principal"),
        timeout=10,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert isinstance(body, list)
    entry = next(
        (s for s in body if s["student_id"] == str(ledger["student_id"])), None
    )
    assert entry is not None, "seeded student missing from the staff roster"
    assert entry["full_name"] == "QA04 Child"
    assert entry["level_enrolled"] == ledger["level_name"]
    assert entry["enrollment_status"] == "Active"
    assert entry["has_ledger"] is True
    assert entry["ledger_status"] == "Partially Paid"
    assert Decimal(str(entry["balance"])) == BALANCE
    assert entry["school_year"] == SCHOOL_YEAR


def test_owner_parent_roster_only_own_children(ledger: dict) -> None:
    """The seeded parent's roster contains exactly their own child."""
    r = requests.get(
        f"{BASE_URL}{STUDENTS_PATH}",
        headers=make_auth_headers("enrolled_parent", oid=ledger["owner_oid"]),
        timeout=10,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert isinstance(body, list)
    assert len(body) == 1
    assert body[0]["student_id"] == str(ledger["student_id"])
    assert body[0]["full_name"] == "QA04 Child"
    assert body[0]["has_ledger"] is True


def test_non_owner_parent_roster_excludes_seeded_student(ledger: dict) -> None:
    """A parent who guards no student gets a roster without the seeded student."""
    r = requests.get(
        f"{BASE_URL}{STUDENTS_PATH}",
        headers=make_auth_headers("enrolled_parent", oid=ledger["non_owner_oid"]),
        timeout=10,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert isinstance(body, list)
    assert all(s["student_id"] != str(ledger["student_id"]) for s in body)