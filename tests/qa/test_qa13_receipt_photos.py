"""QA-13 — BIR paper receipt photo upload (P-4.10, revised).

Acceptance items (openapi/billing.yaml, /v1/billing/payments/{id}/receipt):

* PPLS official receipts are BIR-issued paper receipts — the system never
  generates them. Staff photograph the paper receipt and upload the photo:
  ``POST`` is staff-only (Principal/Admin, Admin/Finance) multipart upload
  (jpeg/png/webp, <= 5 MB) and validates the empty-file case, the image MIME,
  and the size cap with **422** — all **before** the blob store is touched;
* ``GET`` returns a read-only Azure Blob SAS URL (~1 hour) for the stored
  receipt photo (container ``ppls-receipts``), and 404 when the payment does
  not exist or no photo is on file;
* both endpoints are auth-gated (401) and role-gated (teacher/parent -> 403);
* the staff payments list carries the ``receipt_blob_path`` /
  ``receipt_uploaded_by`` / ``receipt_uploaded_at`` fields.

Envelope difference vs QA-12: billing-svc does NOT wrap responses (raw dict /
FastAPI ``{"detail": ...}``) — see QA-05.

Live-service test: runs against a running billing-svc on 127.0.0.1:8001
(the ``qa.yml`` workflow seeds the DDL and starts the service). Skips when
the service is unreachable, unless ``PPLS_QA_REQUIRE_LIVE=1`` (CI).

Like QA-05/QA-12, the fixtures seed the payment rows **directly** into
Postgres (the upload endpoint performs a real Azure blob PUT, which fails
against the CI dummy connection string); SAS generation itself is a pure
local computation, so the SAS assertions need no Azure network call.
"""
from __future__ import annotations

import asyncio
import os
import socket
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from urllib.parse import parse_qs, urlparse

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

RECEIPT_PATH = "/v1/billing/payments/{payment_id}/receipt"
RECEIPTS_CONTAINER = "ppls-receipts"

# A tiny valid-looking JPEG payload (content is irrelevant — the validation
# tests never reach the blob store, and the SAS test seeds the path row).
_TINY_JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 120

# Seeded billing facts (consistent with QA-05): one Pending payment of
# 2,000.00 on a partially-paid ledger.
SCHOOL_YEAR = "2026-2027"
TUITION = Decimal("12000.00")
DISC = Decimal("15.00")
TOTAL_DUE = Decimal("10200.00")
PAID = Decimal("2000.00")
PAID_AT = datetime(2026, 1, 15, 12, 0, 0, tzinfo=UTC)


def make_jwt(role: str, oid: str | None = None) -> str:
    """Mint a locally-signed JWT for the given role.

    ``get_current_user`` decodes with ``verify_signature=False`` (the gateway
    verifies signatures upstream), checking only ``aud``/``exp``/``roles`` — so
    a locally signed token is sufficient for the live test. ``oid`` is the
    Entra user id recorded as ``receipt_uploaded_by`` / ``verified_by``.
    """
    return jwt.encode(
        {
            "aud": JWT_AUDIENCE,
            "roles": [role],
            "oid": oid or str(uuid.uuid4()),
            "exp": int(datetime.now(UTC).timestamp()) + 3600,
        },
        "qa13-test-signing-key",
        algorithm="HS256",
    )


def make_auth_headers(role: str, oid: str | None = None) -> dict[str, str]:
    return {"Authorization": f"Bearer {make_jwt(role, oid)}"}


def _reachable() -> bool:
    with socket.socket() as sock:
        sock.settimeout(1.0)
        return sock.connect_ex((_HOST, _PORT)) == 0


def _require_live_or_skip() -> None:
    if _reachable():
        return
    if REQUIRE_LIVE:
        pytest.fail(f"billing-svc not reachable on {BASE_URL} (required in CI)")
    pytest.skip(f"billing-svc not reachable on {BASE_URL} (start the service)")


@pytest.fixture(autouse=True)
def _require_billing_svc():
    _require_live_or_skip()


def _seed_payment(database_url: str, with_receipt: bool) -> dict:
    """Seed fee schedule -> guardian -> student -> ledger -> one **Pending**
    payment directly into Postgres (bypassing the network blob upload) so the
    receipt endpoints have a row to act on. ``with_receipt`` also sets the
    ``receipt_*`` columns (as a staff upload would have).
    """
    level_name = f"QA13-{uuid.uuid4().hex[:8]}"
    uploader_oid = f"qa13-uploader-{uuid.uuid4().hex}"

    async def _run() -> dict:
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
                        "e": f"qa13-owner-{uuid.uuid4().hex}",
                        "f": "QA13 Owner Parent",
                        "m": "09170000013",
                        "em": "qa13.owner@example.com",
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
                        "fn": "QA13 Child",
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
                        "bal": Decimal("8200.00"),
                    },
                )
            ).scalar_one()
            payment_id = (
                await conn.execute(
                    text(
                        "INSERT INTO billing.payments "
                        "(ledger_id, amount_paid, payment_channel, reference_no, "
                        "verification_sts, paid_at, receipt_blob_path, "
                        "receipt_uploaded_by, receipt_uploaded_at) "
                        "VALUES (:lid, :amt, 'GCash', :ref, 'Pending', :paid_at, "
                        ":rbp, :rbu, :rbat) "
                        "RETURNING payment_id"
                    ),
                    {
                        "lid": ledger_id,
                        "amt": PAID,
                        "ref": f"QA13-{uuid.uuid4().hex[:8]}",
                        "paid_at": PAID_AT,
                        "rbp": (
                            f"blob://{RECEIPTS_CONTAINER}/receipts/{uuid.uuid4()}.jpg"
                            if with_receipt
                            else None
                        ),
                        "rbu": uploader_oid if with_receipt else None,
                        "rbat": PAID_AT if with_receipt else None,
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
            "uploader_oid": uploader_oid,
        }

    return asyncio.run(_run())


def _cleanup(ids: dict) -> None:
    database_url = os.environ["DATABASE_URL"]

    async def _run() -> None:
        engine = create_async_engine(database_url)
        async with engine.begin() as conn:
            # Order respects FKs: payments -> ledgers -> fee; students -> guardian.
            await conn.execute(
                text("DELETE FROM billing.payments WHERE payment_id = :id"),
                {"id": ids["payment_id"]},
            )
            await conn.execute(
                text("DELETE FROM billing.student_ledgers WHERE ledger_id = :id"),
                {"id": ids["ledger_id"]},
            )
            await conn.execute(
                text("DELETE FROM billing.fee_schedules WHERE fee_id = :id"),
                {"id": ids["fee_id"]},
            )
            await conn.execute(
                text("DELETE FROM admissions.students WHERE student_id = :id"),
                {"id": ids["student_id"]},
            )
            await conn.execute(
                text("DELETE FROM admissions.guardians WHERE guardian_id = :id"),
                {"id": ids["guardian_id"]},
            )
        await engine.dispose()

    asyncio.run(_run())


@pytest.fixture(scope="module")
def payment():
    """A seeded Pending payment with NO receipt photo on file."""
    _require_live_or_skip()
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        if REQUIRE_LIVE:
            pytest.fail("DATABASE_URL not set (required in CI)")
        pytest.skip("DATABASE_URL not set (start Postgres)")
    seeded = _seed_payment(database_url, with_receipt=False)
    yield seeded
    _cleanup(seeded)


@pytest.fixture(scope="module")
def payment_with_receipt():
    """A seeded Pending payment WITH a receipt photo row (as an upload leaves)."""
    _require_live_or_skip()
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        if REQUIRE_LIVE:
            pytest.fail("DATABASE_URL not set (required in CI)")
        pytest.skip("DATABASE_URL not set (start Postgres)")
    seeded = _seed_payment(database_url, with_receipt=True)
    yield seeded
    _cleanup(seeded)


# --- Liveness + auth gates ---------------------------------------------------


def test_healthz() -> None:
    """The billing service is up and serving the liveness probe."""
    r = requests.get(f"{BASE_URL}/healthz", timeout=10)
    assert r.status_code == 200
    # billing-svc has no envelope: /healthz is a bare status object.
    assert r.json() == {"status": "ok"}


def test_get_receipt_requires_authentication() -> None:
    """No Bearer token -> 401 (auth runs before the payment lookup)."""
    r = requests.get(
        f"{BASE_URL}{RECEIPT_PATH.format(payment_id=uuid.uuid4())}",
        timeout=10,
    )
    assert r.status_code == 401
    assert "missing bearer token" in r.json()["detail"].lower()


def test_upload_requires_authentication() -> None:
    """No Bearer token -> 401 on the staff-gated upload."""
    r = requests.post(
        f"{BASE_URL}{RECEIPT_PATH.format(payment_id=uuid.uuid4())}",
        files={"file": ("receipt.jpg", _TINY_JPEG, "image/jpeg")},
        timeout=10,
    )
    assert r.status_code == 401
    assert "missing bearer token" in r.json()["detail"].lower()


def test_upload_forbidden_for_teacher() -> None:
    """A teacher is denied the upload -> 403 (router-level role gate)."""
    r = requests.post(
        f"{BASE_URL}{RECEIPT_PATH.format(payment_id=uuid.uuid4())}",
        files={"file": ("receipt.jpg", _TINY_JPEG, "image/jpeg")},
        headers=make_auth_headers("teacher"),
        timeout=10,
    )
    assert r.status_code == 403
    assert r.json()["detail"] == "forbidden"


def test_upload_forbidden_for_parent() -> None:
    """An Enrolled Parent may not upload receipt photos -> 403."""
    r = requests.post(
        f"{BASE_URL}{RECEIPT_PATH.format(payment_id=uuid.uuid4())}",
        files={"file": ("receipt.jpg", _TINY_JPEG, "image/jpeg")},
        headers=make_auth_headers("enrolled_parent"),
        timeout=10,
    )
    assert r.status_code == 403
    assert r.json()["detail"] == "forbidden"


def test_get_receipt_forbidden_for_teacher() -> None:
    """A teacher may not fetch receipt SAS URLs -> 403."""
    r = requests.get(
        f"{BASE_URL}{RECEIPT_PATH.format(payment_id=uuid.uuid4())}",
        headers=make_auth_headers("teacher"),
        timeout=10,
    )
    assert r.status_code == 403
    assert r.json()["detail"] == "forbidden"


# --- 404s (payment existence / photo presence) --------------------------------


def test_get_receipt_unknown_payment_404() -> None:
    """A valid principal token but an unknown payment id -> 404."""
    r = requests.get(
        f"{BASE_URL}{RECEIPT_PATH.format(payment_id=uuid.uuid4())}",
        headers=make_auth_headers("principal"),
        timeout=10,
    )
    assert r.status_code == 404
    assert "payment not found" in r.json()["detail"].lower()


def test_upload_unknown_payment_404() -> None:
    """A valid upload part but an unknown payment id -> 404 (no orphan blob)."""
    r = requests.post(
        f"{BASE_URL}{RECEIPT_PATH.format(payment_id=uuid.uuid4())}",
        files={"file": ("receipt.jpg", _TINY_JPEG, "image/jpeg")},
        headers=make_auth_headers("principal"),
        timeout=10,
    )
    assert r.status_code == 404
    assert "payment not found" in r.json()["detail"].lower()


def test_get_receipt_no_photo_404(payment: dict) -> None:
    """The payment exists but no receipt photo is on file -> 404."""
    r = requests.get(
        f"{BASE_URL}{RECEIPT_PATH.format(payment_id=payment['payment_id'])}",
        headers=make_auth_headers("principal"),
        timeout=10,
    )
    assert r.status_code == 404
    assert "no receipt photo" in r.json()["detail"].lower()


# --- Upload validation (all pre-blob: CI-safe with the dummy connection) ----


def test_upload_empty_file_422(payment: dict) -> None:
    """An empty upload is rejected with 422 before any blob write."""
    r = requests.post(
        f"{BASE_URL}{RECEIPT_PATH.format(payment_id=payment['payment_id'])}",
        files={"file": ("receipt.jpg", b"", "image/jpeg")},
        headers=make_auth_headers("principal"),
        timeout=10,
    )
    assert r.status_code == 422
    assert "empty" in r.json()["detail"].lower()


def test_upload_non_image_422(payment: dict) -> None:
    """A non-image MIME (pdf) is rejected with 422 before any blob write."""
    r = requests.post(
        f"{BASE_URL}{RECEIPT_PATH.format(payment_id=payment['payment_id'])}",
        files={"file": ("receipt.pdf", b"%PDF-1.4 fake", "application/pdf")},
        headers=make_auth_headers("principal"),
        timeout=10,
    )
    assert r.status_code == 422
    assert "image/jpeg" in r.json()["detail"]


def test_upload_oversized_422(payment: dict) -> None:
    """A file over the 5 MB cap is rejected with 422 (no blob write)."""
    oversized = b"\xff\xd8\xff\xe0" + b"\x00" * (5 * 1024 * 1024)
    r = requests.post(
        f"{BASE_URL}{RECEIPT_PATH.format(payment_id=payment['payment_id'])}",
        files={"file": ("receipt.jpg", oversized, "image/jpeg")},
        headers=make_auth_headers("principal"),
        timeout=30,
    )
    assert r.status_code == 422
    assert "5 mb" in r.json()["detail"].lower()


# --- SAS happy path + staff list fields ---------------------------------------


def _assert_read_only_sas(url: str) -> None:
    """Shared SAS assertions (mirrors QA-03/QA-12): https Azure Blob URL,
    read-only, ~1 hour expiry, receipts container."""
    parsed = urlparse(url)
    assert parsed.scheme == "https"
    # blobs.py builds the host as <account>.<EndpointSuffix> (suffix defaults
    # to core.windows.net), so accept the classic Azure Storage endpoint form.
    assert parsed.netloc.endswith(".core.windows.net")
    assert f"/{RECEIPTS_CONTAINER}/" in parsed.path
    q = parse_qs(parsed.query)
    # blobs.py signs with SAS version 2021-08-06 (shared/ppls_core/blobs.py).
    assert q["sv"] == ["2021-08-06"]
    assert "sig" in q
    assert "se" in q
    sp = q["sp"][0]
    assert "r" in sp
    assert "w" not in sp
    assert "d" not in sp
    se = datetime.fromisoformat(q["se"][0])  # py3.11+ parses the trailing Z
    delta = (se - datetime.now(UTC)).total_seconds()
    assert 2700 < delta <= 3660


def test_get_receipt_returns_read_only_sas(payment_with_receipt: dict) -> None:
    """Principal gets 200: read-only SAS URL for the receipt photo, ~1h
    expiry, and the upload audit fields echoed back."""
    seeded = payment_with_receipt
    r = requests.get(
        f"{BASE_URL}{RECEIPT_PATH.format(payment_id=seeded['payment_id'])}",
        headers=make_auth_headers("principal"),
        timeout=10,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    # Bare response dict (billing-svc has no envelope).
    assert body["payment_id"] == str(seeded["payment_id"])
    assert body["receipt_blob_path"].startswith(
        f"blob://{RECEIPTS_CONTAINER}/receipts/"
    )
    assert body["receipt_uploaded_by"] == seeded["uploader_oid"]
    assert body["receipt_uploaded_at"] is not None
    _assert_read_only_sas(body["url"])
    exp = datetime.fromisoformat(body["expires_at"])
    exp_delta = (exp - datetime.now(UTC)).total_seconds()
    assert 2700 < exp_delta <= 3660


def test_payment_list_exposes_receipt_fields(payment_with_receipt: dict) -> None:
    """The staff payments list carries the receipt_* fields (009 migration)."""
    seeded = payment_with_receipt
    r = requests.get(
        f"{BASE_URL}/v1/billing/payments",
        headers=make_auth_headers("principal"),
        timeout=10,
    )
    assert r.status_code == 200, r.text
    row = next(
        (p for p in r.json() if p["payment_id"] == str(seeded["payment_id"])),
        None,
    )
    assert row is not None, "QA13 payment missing from the staff payments list"
    assert row["receipt_blob_path"].startswith(
        f"blob://{RECEIPTS_CONTAINER}/receipts/"
    )
    assert row["receipt_uploaded_by"] == seeded["uploader_oid"]
    assert row["receipt_uploaded_at"] is not None