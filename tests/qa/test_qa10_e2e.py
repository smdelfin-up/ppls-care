"""QA-10 — end-to-end enrollment→ledger→receipt flow (P-9.10).

Drives the full cross-service journey against the three live services (started
by ``qa.yml``) and asserts the whole chain plus the NUMERIC(10,2) balance math:

    inquiry → enroll → StudentEnrolled → ledger created
    → proof upload → verify → PaymentVerified → receipt PDF + parent notification

The test acts as the **Event Grid broker**: in CI the services publish their
domain events to the in-process mock topic endpoint (``PPLS_MOCK_EVENTGRID_PORT``,
default 9000), so this module captures them and forwards each to the consumer
webhook that would receive it in production:

* ``admissions.student.enrolled`` → billing-svc ``POST /v1/billing/events``
  (ledger initialization, P-4.4);
* ``billing.payment.verified`` → engagement-svc ``POST /v1/engagement/events``
  (parent "payment received" notification, P-5.6).

The receipt PDF (P-4.10) is produced by driving the real
``services.receipt.generate_receipt`` in-process against the live DB with a mock
blob store: CI has no real Azure account (dummy blob connection string), so the
live billing-svc consumer's blob upload cannot succeed here. This mirrors
``services/billing-svc/verify_p410.py``. Asserted: a valid PDF is rendered and
``billing.payments.receipt_blob_path`` is persisted.

Live-service test: skips when any of the three services is unreachable (or
``DATABASE_URL`` is unset), unless ``PPLS_QA_REQUIRE_LIVE=1`` (CI), in which case
a missing service fails the run — mirroring QA-01..09.
"""
from __future__ import annotations

import asyncio
import json
import os
import socket
import sys
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import jwt
import pytest
import requests
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

REQUIRE_LIVE = os.environ.get("PPLS_QA_REQUIRE_LIVE") == "1"
MOCK_PORT = int(os.environ.get("PPLS_MOCK_EVENTGRID_PORT", "9000"))
JWT_AUDIENCE = os.environ.get("JWT_AUDIENCE", "ppls-care")

_ADMISSIONS = os.environ.get("PPLS_ADMISSIONS_URL", "http://127.0.0.1:8000")
_BILLING = os.environ.get("PPLS_BILLING_URL", "http://127.0.0.1:8001")
_ENGAGEMENT = os.environ.get("PPLS_ENGAGEMENT_URL", "http://127.0.0.1:8002")

# Billing facts (consistent with QA-04/05/06 + verify_p410.py): tuition
# 12,000.00 at a 15% sibling discount -> total_due 10,200.00; one payment of
# 2,000.00 -> balance 8,200.00, "Partially Paid".
SCHOOL_YEAR = "2026-2027"
TUITION = Decimal("12000.00")
DISC = Decimal("15.00")
TOTAL_DUE = Decimal("10200.00")
PAID = Decimal("2000.00")
BALANCE = Decimal("8200.00")

RECEIPTS_CONTAINER = "ppls-receipts"

# Unique level name so the seeded fee schedule (and the student's
# level_enrolled) never collide with other QA tests or seed data.
LEVEL_NAME = f"QA10-{uuid.uuid4().hex[:8]}"

VALID_INQUIRY = {
    "name": "QA E2E Guardian",
    "contact": "09170000010",
    "source": "Referral",
    "level_of_interest": LEVEL_NAME,
}

ENROLL = {
    "guardian": {
        "full_name": "QA E2E Guardian",
        "mobile_no": "09170000010",
        "email": "qa10.guardian@example.com",
    },
    "student": {"full_name": "QA E2E Student", "dob": "2018-05-01"},
    "level_enrolled": LEVEL_NAME,
    "school_year": SCHOOL_YEAR,
}


# --- Mock Event Grid topic endpoint (records published event batches). ---
CAPTURED_EVENTS: list = []
_CAPTURE_LOCK = threading.Lock()


class _EGHandler(BaseHTTPRequestHandler):
    """Accepts the Event Grid topic POST (a single-event batch) and records it."""

    def do_POST(self):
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
    """Serve the mock Event Grid topic endpoint the services publish to.

    ``qa.yml`` sets each service's ``EVENTGRID_TOPIC_ENDPOINT`` to
    ``http://127.0.0.1:<MOCK_PORT>``, so the ``StudentEnrolled`` /
    ``PaymentVerified`` events are captured here for forwarding + assertion.
    """
    server = ThreadingHTTPServer(("127.0.0.1", MOCK_PORT), _EGHandler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield
    server.shutdown()


def _reachable(url: str) -> bool:
    host = urlparse(url).hostname or "127.0.0.1"
    port = urlparse(url).port or 80
    with socket.socket() as sock:
        sock.settimeout(1.0)
        return sock.connect_ex((host, port)) == 0


def _require_all_services() -> None:
    """Fail in CI (PPLS_QA_REQUIRE_LIVE=1) or skip locally when any is down."""
    for name, url in (
        ("admissions-svc", _ADMISSIONS),
        ("billing-svc", _BILLING),
        ("engagement-svc", _ENGAGEMENT),
    ):
        if not _reachable(url):
            if REQUIRE_LIVE:
                pytest.fail(f"{name} not reachable on {url} (required in CI)")
            pytest.skip(f"{name} not reachable on {url} (start the service)")


@pytest.fixture(autouse=True)
def _require_services():
    _require_all_services()


def _principal_token() -> str:
    """A locally-signed principal JWT (the services do not verify signatures)."""
    return jwt.encode(
        {
            "aud": JWT_AUDIENCE,
            "roles": ["principal"],
            "oid": str(uuid.uuid4()),
            "exp": int((datetime.now(UTC) + timedelta(hours=1)).timestamp()),
        },
        "qa10-test-signing-key",
        algorithm="HS256",
    )


def _post(base: str, path: str, payload, headers: dict | None = None) -> requests.Response:
    return requests.post(f"{base}{path}", json=payload, headers=headers or {}, timeout=15)


def _patch(base: str, path: str, payload, headers: dict | None = None) -> requests.Response:
    return requests.patch(f"{base}{path}", json=payload, headers=headers or {}, timeout=15)


def _wait_for_event(predicate, timeout: float = 10.0):
    """Return the most recent captured event matching ``predicate`` (or fail)."""
    deadline = time.monotonic() + timeout
    while True:
        with _CAPTURE_LOCK:
            events = [e for e in CAPTURED_EVENTS if predicate(e)]
        if events:
            return events[-1]
        if time.monotonic() > deadline:
            pytest.fail("timed out waiting for a captured Event Grid event")
        time.sleep(0.1)


def _create_lead() -> str:
    """Create a fresh lead via the public intake (retry on 429, QA-01 window)."""
    deadline = time.monotonic() + 75.0
    while True:
        r = _post(_ADMISSIONS, "/v1/admissions/inquiries", VALID_INQUIRY)
        if r.status_code == 201:
            return r.json()["data"]["lead_id"]
        if r.status_code == 429 and time.monotonic() < deadline:
            time.sleep(3)
            continue
        pytest.fail(f"unexpected inquiry status {r.status_code}: {r.text}")


# --- Direct Postgres helpers (seed / read / cleanup), mirroring QA-04/05. ---
def _seed_fee_schedule(database_url: str) -> uuid.UUID:
    async def _run() -> uuid.UUID:
        engine = create_async_engine(database_url)
        try:
            async with engine.begin() as conn:
                fee_id = (
                    await conn.execute(
                        text(
                            "INSERT INTO billing.fee_schedules "
                            "(school_year, level_name, tuition_amount, sibling_disc_pct) "
                            "VALUES (:y, :l, :t, :d) RETURNING fee_id"
                        ),
                        {"y": SCHOOL_YEAR, "l": LEVEL_NAME, "t": TUITION, "d": DISC},
                    )
                ).scalar_one()
        finally:
            await engine.dispose()
        return fee_id

    return asyncio.run(_run())


def _read_ledger(database_url: str, student_id: uuid.UUID) -> dict:
    async def _run() -> dict:
        engine = create_async_engine(database_url)
        try:
            async with engine.connect() as conn:
                row = (
                    await conn.execute(
                        text(
                            "SELECT ledger_id, total_due, balance, ledger_status "
                            "FROM billing.student_ledgers WHERE student_ref_id = :sid"
                        ),
                        {"sid": student_id},
                    )
                ).one()
        finally:
            await engine.dispose()
        return {
            "ledger_id": row[0],
            "total_due": row[1],
            "balance": row[2],
            "ledger_status": row[3],
        }

    return asyncio.run(_run())


def _read_receipt_path(database_url: str, payment_id: uuid.UUID):
    async def _run():
        engine = create_async_engine(database_url)
        try:
            async with engine.connect() as conn:
                row = (
                    await conn.execute(
                        text(
                            "SELECT receipt_blob_path FROM billing.payments "
                            "WHERE payment_id = :pid"
                        ),
                        {"pid": payment_id},
                    )
                ).scalar_one()
        finally:
            await engine.dispose()
        return row

    return asyncio.run(_run())


def _generate_receipt(database_url: str, payment_id: uuid.UUID) -> tuple[str, bytes]:
    """Drive the real ``generate_receipt`` in-process with a mock blob store.

    CI has no real Azure account, so the live billing-svc consumer's blob upload
    cannot succeed; this mirrors ``services/billing-svc/verify_p410.py``
    (MockBlobStore). Returns ``(receipt_uri, pdf_bytes)``.
    """
    svc_dir = Path(__file__).resolve().parents[2] / "services" / "billing-svc"
    if str(svc_dir) not in sys.path:
        sys.path.insert(0, str(svc_dir))
    # The bare module names ``services`` and ``models`` are shared by every
    # service directory on pytest's pythonpath. QA-07 already imported
    # engagement-svc's ``services`` package (for ``notify``), so
    # ``from services.receipt import ...`` resolves against the wrong package
    # and raises ModuleNotFoundError. Load billing-svc's ``models`` and
    # ``receipt`` modules directly by file path instead, so receipt.py's own
    # ``from models import ...`` binds billing's ORM classes. The prior
    # ``models`` binding is restored so no other test is affected.
    import importlib.util

    def _load_module(name: str, path: Path):
        spec = importlib.util.spec_from_file_location(name, path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
        return mod

    _prev_models = sys.modules.get("models")
    try:
        _load_module("models", svc_dir / "models.py")
        _receipt_mod = _load_module(
            "ppls_billing_receipt", svc_dir / "services" / "receipt.py"
        )
        generate_receipt = _receipt_mod.generate_receipt
    finally:
        if _prev_models is None:
            sys.modules.pop("models", None)
        else:
            sys.modules["models"] = _prev_models

    class _MockBlob:
        def __init__(self) -> None:
            self.uploads: dict[str, bytes] = {}

        async def upload(self, path: str, data: bytes) -> str:
            self.uploads[path.lstrip("/")] = data
            return f"blob://{RECEIPTS_CONTAINER}/{path.lstrip('/')}"

    blob = _MockBlob()

    async def _run() -> str | None:
        engine = create_async_engine(database_url)
        session = AsyncSession(engine)
        try:
            return await generate_receipt(session, payment_id, blob)
        finally:
            await session.close()
            await engine.dispose()

    uri = asyncio.run(_run())
    pdf = blob.uploads.get(f"receipts/{payment_id}.pdf", b"")
    return uri, pdf


def _cleanup(database_url: str, ids: dict) -> None:
    async def _run() -> None:
        engine = create_async_engine(database_url)
        try:
            async with engine.begin() as conn:
                # Order respects FKs: payments -> ledgers -> fee; students ->
                # docs/guardian; lead; engagement dedup row.
                await conn.execute(
                    text("DELETE FROM billing.payments WHERE payment_id = :id"),
                    {"id": ids.get("payment_id")},
                )
                await conn.execute(
                    text("DELETE FROM billing.student_ledgers WHERE ledger_id = :id"),
                    {"id": ids.get("ledger_id")},
                )
                await conn.execute(
                    text("DELETE FROM billing.fee_schedules WHERE fee_id = :id"),
                    {"id": ids.get("fee_id")},
                )
                await conn.execute(
                    text("DELETE FROM admissions.student_docs WHERE student_id = :id"),
                    {"id": ids.get("student_id")},
                )
                await conn.execute(
                    text("DELETE FROM admissions.students WHERE student_id = :id"),
                    {"id": ids.get("student_id")},
                )
                await conn.execute(
                    text("DELETE FROM admissions.guardians WHERE guardian_id = :id"),
                    {"id": ids.get("guardian_id")},
                )
                await conn.execute(
                    text("DELETE FROM admissions.inquiry_leads WHERE lead_id = :id"),
                    {"id": ids.get("lead_id")},
                )
                await conn.execute(
                    text("DELETE FROM engagement.processed_events WHERE event_id = :id"),
                    {"id": ids.get("verified_event_id")},
                )
        finally:
            await engine.dispose()

    asyncio.run(_run())


@pytest.fixture(scope="module")
def chain(_mock_eventgrid):
    """Run the full enrollment→ledger→receipt chain once; yield its state.

    The test acts as the Event Grid broker, forwarding each captured domain
    event to the consumer webhook that would receive it in production.
    """
    _require_all_services()
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        if REQUIRE_LIVE:
            pytest.fail("DATABASE_URL not set (required in CI)")
        pytest.skip("DATABASE_URL not set (start Postgres)")

    # 1. Seed the fee schedule the ledger init will look up (level + year).
    fee_id = _seed_fee_schedule(database_url)

    # 2. Public inquiry intake -> lead.
    lead_id = _create_lead()

    # 3. Enroll the lead (staff) -> Active student + StudentEnrolled event.
    headers = {
        "Authorization": f"Bearer {_principal_token()}",
        "Idempotency-Key": str(uuid.uuid4()),
    }
    r = _post(_ADMISSIONS, f"/v1/admissions/leads/{lead_id}/enroll", ENROLL, headers)
    assert r.status_code == 201, r.text
    student = r.json()["data"]
    student_id = uuid.UUID(student["student_id"])
    guardian_id = uuid.UUID(student["guardian_id"])

    # 4. Forward StudentEnrolled to the billing consumer -> ledger created.
    enrolled_event = _wait_for_event(
        lambda e: (e.get("type") or e.get("eventType")) == "admissions.student.enrolled"
        and e.get("data", {}).get("student_id") == str(student_id)
    )
    r = _post(_BILLING, "/v1/billing/events", [enrolled_event])
    assert r.status_code == 200, r.text
    ledger_resp = r.json()
    ledger = _read_ledger(database_url, student_id)

    # 5. Proof-of-payment upload (staff) -> Pending payment.
    proof = {
        "ledger_id": str(ledger["ledger_id"]),
        "amount_paid": str(PAID),
        "payment_channel": "GCash",
        "proof_url": f"blob://ppls-docs/proofs/{uuid.uuid4().hex}.png",
        "reference_no": f"QA10-{uuid.uuid4().hex[:8]}",
    }
    r = _post(_BILLING, "/v1/billing/payments/proof", proof, headers)
    assert r.status_code == 201, r.text
    payment = r.json()
    payment_id = uuid.UUID(payment["payment_id"])

    # 6. Verify the payment -> balance decremented + PaymentVerified event.
    r = _patch(
        _BILLING,
        f"/v1/billing/payments/{payment_id}/verify",
        {"decision": "Verified"},
        headers,
    )
    assert r.status_code == 200, r.text
    verify_resp = r.json()
    verified_event = _wait_for_event(
        lambda e: (e.get("type") or e.get("eventType")) == "billing.payment.verified"
        and e.get("data", {}).get("payment_id") == str(payment_id)
    )
    verified_event_id = uuid.UUID(verified_event["id"])

    # 7. Receipt PDF: drive the real generate_receipt in-process (mock blob).
    receipt_uri, pdf_bytes = _generate_receipt(database_url, payment_id)
    receipt_path_db = _read_receipt_path(database_url, payment_id)

    # 8. Forward PaymentVerified to the engagement consumer -> notification.
    r = _post(_ENGAGEMENT, "/v1/engagement/events", [verified_event])
    assert r.status_code == 200, r.text
    notif_resp = r.json()

    ids = {
        "fee_id": fee_id,
        "lead_id": lead_id,
        "student_id": student_id,
        "guardian_id": guardian_id,
        "ledger_id": ledger["ledger_id"],
        "payment_id": payment_id,
        "verified_event_id": verified_event_id,
    }
    yield {
        **ids,
        "student": student,
        "enrolled_event": enrolled_event,
        "ledger_resp": ledger_resp,
        "ledger": ledger,
        "payment": payment,
        "verify_resp": verify_resp,
        "verified_event": verified_event,
        "receipt_uri": receipt_uri,
        "pdf_bytes": pdf_bytes,
        "receipt_path_db": receipt_path_db,
        "notif_resp": notif_resp,
    }

    _cleanup(database_url, ids)


# --- Tests (each asserts one stage of the chain). ---
def test_healthz_all_services() -> None:
    """All three services are up and serving the liveness probe."""
    for name, url in (
        ("admissions-svc", _ADMISSIONS),
        ("billing-svc", _BILLING),
        ("engagement-svc", _ENGAGEMENT),
    ):
        r = requests.get(f"{url}/healthz", timeout=10)
        assert r.status_code == 200, f"{name} /healthz -> {r.status_code}: {r.text}"


def test_enroll_creates_active_student(chain: dict) -> None:
    """QA-10: enroll -> student Active at the seeded level (chain stage 3)."""
    student = chain["student"]
    assert student["enrollment_status"] == "Active"
    assert student["level_enrolled"] == LEVEL_NAME
    uuid.UUID(student["student_id"])  # must parse as UUIDs
    uuid.UUID(student["lead_id"])
    uuid.UUID(student["guardian_id"])


def test_student_enrolled_event_emitted(chain: dict) -> None:
    """QA-10: the StudentEnrolled event carries the full enrollment payload."""
    event = chain["enrolled_event"]
    student = chain["student"]
    assert (event.get("type") or event.get("eventType")) == "admissions.student.enrolled"
    assert event["subject"] == f"/admissions/students/{student['student_id']}"
    data = event["data"]
    assert data["student_id"] == student["student_id"]
    assert data["lead_id"] == student["lead_id"]
    assert data["guardian_id"] == student["guardian_id"]
    assert data["level_enrolled"] == LEVEL_NAME
    assert data["school_year"] == SCHOOL_YEAR
    assert data["enrollment_status"] == "Active"


def test_ledger_created_on_enroll(chain: dict) -> None:
    """QA-10: StudentEnrolled -> billing consumer creates an Open ledger."""
    assert chain["ledger_resp"]["initialized"] == 1
    assert chain["ledger_resp"]["student_ref_ids"] == [str(chain["student_id"])]
    ledger = chain["ledger"]
    assert Decimal(str(ledger["total_due"])) == TOTAL_DUE
    assert Decimal(str(ledger["balance"])) == TOTAL_DUE
    assert ledger["ledger_status"] == "Open"


def test_proof_upload_creates_pending_payment(chain: dict) -> None:
    """QA-10: proof upload -> a Pending payment on the student's ledger."""
    payment = chain["payment"]
    assert payment["verification_sts"] == "Pending"
    assert Decimal(str(payment["amount_paid"])) == PAID
    assert payment["ledger_id"] == str(chain["ledger_id"])
    assert payment["payment_channel"] == "GCash"


def test_verify_decrements_balance(chain: dict) -> None:
    """QA-10: verify -> balance decremented NUMERIC(10,2), Partially Paid."""
    resp = chain["verify_resp"]
    assert resp["verification_sts"] == "Verified"
    assert resp["payment_id"] == str(chain["payment_id"])
    assert Decimal(str(resp["balance"])) == BALANCE
    assert resp["ledger_status"] == "Partially Paid"


def test_payment_verified_event_emitted(chain: dict) -> None:
    """QA-10: verify emits PaymentVerified with the post-verify balance."""
    event = chain["verified_event"]
    assert (event.get("type") or event.get("eventType")) == "billing.payment.verified"
    data = event["data"]
    assert data["payment_id"] == str(chain["payment_id"])
    assert data["student_ref_id"] == str(chain["student_id"])
    assert data["decision"] == "Verified"
    assert Decimal(str(data["amount_paid"])) == PAID
    assert Decimal(str(data["balance"])) == BALANCE
    assert data["ledger_status"] == "Partially Paid"


def test_receipt_pdf_produced(chain: dict) -> None:
    """QA-10: PaymentVerified -> a valid receipt PDF + persisted blob path."""
    payment_id = chain["payment_id"]
    expected_uri = f"blob://{RECEIPTS_CONTAINER}/receipts/{payment_id}.pdf"
    assert chain["receipt_uri"] == expected_uri
    assert chain["receipt_path_db"] == expected_uri  # persisted on the payment
    pdf = chain["pdf_bytes"]
    assert pdf.startswith(b"%PDF-"), "receipt is not a valid PDF"
    assert f"RCP-{payment_id.hex.upper()}".encode() in pdf, "receipt no missing"
    assert b"2,000.00" in pdf, "amount missing from receipt"


def test_parent_notification_dispatched(chain: dict) -> None:
    """QA-10: PaymentVerified -> engagement consumer notifies the parent."""
    resp = chain["notif_resp"]
    assert resp["notified"] == 1
    assert resp["notifications"] == [str(chain["verified_event_id"])]




