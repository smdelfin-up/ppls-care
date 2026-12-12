"""QA-12 — student photos (headshot + full body, 008 migration).

Acceptance items (openapi/admissions.yaml, /v1/admissions/students/{id}/photos):

* ``GET`` photos is auth-gated (401) and role-gated like the Student Bios
  roster (Principal/Admin, Admin/Finance, Enrolled Parent); an unknown
  student — or another family's student for a parent — is 404;
* ``GET`` photos returns read-only Azure Blob SAS URLs (~1 hour) for the
  headshot/full-body slots (``null`` when not on file), and the roster
  carries the ``has_headshot`` / ``has_fullbody`` flags;
* ``POST`` photos is staff-only (teacher and parent → 403) and validates
  ``photo_type``, the empty-file case, the image MIME, and the 5 MB size
  cap with 422 — all **before** the blob store is touched.

Live-service test: runs against a running admissions-svc on 127.0.0.1:8000
(the ``qa.yml`` workflow seeds the DDL and starts the service). Skips when
the service is unreachable, unless ``PPLS_QA_REQUIRE_LIVE=1`` (CI).

Like QA-03, the happy-path fixture inserts the student row **directly**
into Postgres (the upload endpoint performs a real Azure blob PUT, which
fails against the CI dummy connection string); SAS generation itself is a
pure local computation, so the SAS assertions need no Azure network call.
"""
from __future__ import annotations

import asyncio
import os
import socket
import uuid
from datetime import UTC, date, datetime
from urllib.parse import parse_qs, urlparse

import jwt
import pytest
import requests
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

BASE_URL = os.environ.get("PPLS_ADMISSIONS_URL", "http://127.0.0.1:8000")
REQUIRE_LIVE = os.environ.get("PPLS_QA_REQUIRE_LIVE") == "1"
JWT_AUDIENCE = os.environ.get("JWT_AUDIENCE", "ppls-care")

_HOST = urlparse(BASE_URL).hostname or "127.0.0.1"
_PORT = urlparse(BASE_URL).port or 8000

PHOTOS_PATH = "/v1/admissions/students/{student_id}/photos"

# A tiny valid-looking JPEG payload (content is irrelevant — the validation
# tests never reach the blob store, and the SAS test inserts the path row).
_TINY_JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 120


def make_jwt(role: str, oid: str | None = None) -> str:
    """Mint a locally-signed JWT for the given role.

    ``get_current_user`` decodes with ``verify_signature=False`` (the gateway
    verifies signatures upstream), checking only ``aud``/``exp``/``roles`` — so
    a locally signed token is sufficient for the live test. ``oid`` defaults
    to a random value; the parent-visibility tests pin it to the guardian's
    ``entra_user_id``.
    """
    return jwt.encode(
        {
            "aud": JWT_AUDIENCE,
            "roles": [role],
            "oid": oid or str(uuid.uuid4()),
            "exp": int(datetime.now(UTC).timestamp()) + 3600,
        },
        "qa12-test-signing-key",
        algorithm="HS256",
    )


def make_auth_headers(role: str, oid: str | None = None) -> dict[str, str]:
    return {"Authorization": f"Bearer {make_jwt(role, oid)}"}


def _reachable() -> bool:
    with socket.socket() as sock:
        sock.settimeout(1.0)
        return sock.connect_ex((_HOST, _PORT)) == 0


@pytest.fixture(autouse=True)
def _require_admissions_svc():
    """Fail in CI (PPLS_QA_REQUIRE_LIVE=1) or skip locally when unreachable."""
    if not _reachable():
        if REQUIRE_LIVE:
            pytest.fail(f"admissions-svc not reachable on {BASE_URL} (required in CI)")
        pytest.skip(f"admissions-svc not reachable on {BASE_URL} (start the service)")


@pytest.fixture(scope="module")
def student_with_headshot():
    """Insert a guardian + a student with a headshot path directly (bypassing
    the network blob upload) so the SAS endpoint has a row to look up.

    Yields ``(guardian_id, student_id, entra_user_id)`` and cleans the rows
    up afterwards (student first — FK on guardian_id).
    """
    if not _reachable():
        if REQUIRE_LIVE:
            pytest.fail(f"admissions-svc not reachable on {BASE_URL} (required in CI)")
        pytest.skip(f"admissions-svc not reachable on {BASE_URL} (start the service)")
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        if REQUIRE_LIVE:
            pytest.fail("DATABASE_URL not set (required in CI)")
        pytest.skip("DATABASE_URL not set (start Postgres)")

    entra_user_id = f"qa12-{uuid.uuid4().hex}"

    async def _setup() -> tuple[uuid.UUID, uuid.UUID]:
        engine = create_async_engine(database_url)
        async with engine.begin() as conn:
            guardian_id = (
                await conn.execute(
                    text(
                        "INSERT INTO admissions.guardians "
                        "(entra_user_id, full_name, mobile_no, email) "
                        "VALUES (:e, :f, :m, :em) RETURNING guardian_id"
                    ),
                    {
                        "e": entra_user_id,
                        "f": "QA12 Guardian",
                        "m": "09170000012",
                        "em": "qa12@example.com",
                    },
                )
            ).scalar_one()
            student_id = (
                await conn.execute(
                    text(
                        "INSERT INTO admissions.students "
                        "(guardian_id, full_name, dob, level_enrolled, headshot_path) "
                        "VALUES (:g, :fn, :dob, :lvl, :hs) RETURNING student_id"
                    ),
                    {
                        "g": guardian_id,
                        "fn": "QA12 Student",
                        "dob": date(2019, 1, 15),  # asyncpg requires a date object for DATE
                        "lvl": "Preschool",
                        "hs": f"blob://ppls-docs/students/{uuid.uuid4()}/headshot.jpg",
                    },
                )
            ).scalar_one()
        await engine.dispose()
        return guardian_id, student_id

    guardian_id, student_id = asyncio.run(_setup())
    yield guardian_id, student_id, entra_user_id

    async def _teardown() -> None:
        engine = create_async_engine(database_url)
        async with engine.begin() as conn:
            await conn.execute(
                text("DELETE FROM admissions.students WHERE student_id = :id"),
                {"id": student_id},
            )
            await conn.execute(
                text("DELETE FROM admissions.guardians WHERE guardian_id = :id"),
                {"id": guardian_id},
            )
        await engine.dispose()

    asyncio.run(_teardown())


# --- Liveness + auth gates ---------------------------------------------------


def test_healthz() -> None:
    """The admissions service is up and serving the liveness probe."""
    r = requests.get(f"{BASE_URL}/healthz", timeout=10)
    assert r.status_code == 200
    body = r.json()
    assert body["success"] is True
    assert body["data"]["status"] == "ok"


def test_get_photos_requires_authentication() -> None:
    """No Bearer token -> 401 (auth runs before the DB lookup)."""
    r = requests.get(
        f"{BASE_URL}{PHOTOS_PATH.format(student_id=uuid.uuid4())}",
        timeout=10,
    )
    assert r.status_code == 401
    body = r.json()
    assert body["success"] is False
    assert body["error"]["code"] == "UNAUTHORIZED"


def test_upload_requires_authentication() -> None:
    """No Bearer token -> 401 on the staff-gated upload."""
    r = requests.post(
        f"{BASE_URL}{PHOTOS_PATH.format(student_id=uuid.uuid4())}",
        params={"photo_type": "headshot"},
        files={"file": ("photo.jpg", _TINY_JPEG, "image/jpeg")},
        timeout=10,
    )
    assert r.status_code == 401
    body = r.json()
    assert body["success"] is False
    assert body["error"]["code"] == "UNAUTHORIZED"


def test_upload_forbidden_for_teacher() -> None:
    """A teacher (read-only on Admissions) is denied the upload -> 403."""
    r = requests.post(
        f"{BASE_URL}{PHOTOS_PATH.format(student_id=uuid.uuid4())}",
        params={"photo_type": "headshot"},
        files={"file": ("photo.jpg", _TINY_JPEG, "image/jpeg")},
        headers=make_auth_headers("teacher"),
        timeout=10,
    )
    assert r.status_code == 403
    body = r.json()
    assert body["success"] is False
    assert body["error"]["code"] == "FORBIDDEN"


def test_upload_forbidden_for_parent() -> None:
    """An Enrolled Parent may view photos but not upload -> 403."""
    r = requests.post(
        f"{BASE_URL}{PHOTOS_PATH.format(student_id=uuid.uuid4())}",
        params={"photo_type": "headshot"},
        files={"file": ("photo.jpg", _TINY_JPEG, "image/jpeg")},
        headers=make_auth_headers("enrolled_parent"),
        timeout=10,
    )
    assert r.status_code == 403
    body = r.json()
    assert body["success"] is False
    assert body["error"]["code"] == "FORBIDDEN"


def test_get_photos_unknown_student_404() -> None:
    """A valid principal token but a non-existent student -> 404."""
    r = requests.get(
        f"{BASE_URL}{PHOTOS_PATH.format(student_id=uuid.uuid4())}",
        headers=make_auth_headers("principal"),
        timeout=10,
    )
    assert r.status_code == 404
    body = r.json()
    assert body["success"] is False
    assert body["error"]["code"] == "NOT_FOUND"


# --- Upload validation (all pre-blob: CI-safe with the dummy connection) ----


def test_upload_invalid_photo_type_422() -> None:
    """An unknown photo_type is rejected with 422 VALIDATION_ERROR."""
    r = requests.post(
        f"{BASE_URL}{PHOTOS_PATH.format(student_id=uuid.uuid4())}",
        params={"photo_type": "sideview"},
        files={"file": ("photo.jpg", _TINY_JPEG, "image/jpeg")},
        headers=make_auth_headers("principal"),
        timeout=10,
    )
    assert r.status_code == 422
    body = r.json()
    assert body["success"] is False
    assert body["error"]["code"] == "VALIDATION_ERROR"


def test_upload_empty_file_422() -> None:
    """An empty upload is rejected with 422 (mirrors the docs upload rule)."""
    r = requests.post(
        f"{BASE_URL}{PHOTOS_PATH.format(student_id=uuid.uuid4())}",
        params={"photo_type": "headshot"},
        files={"file": ("photo.jpg", b"", "image/jpeg")},
        headers=make_auth_headers("principal"),
        timeout=10,
    )
    assert r.status_code == 422
    body = r.json()
    assert body["success"] is False
    assert body["error"]["code"] == "VALIDATION_ERROR"


def test_upload_non_image_422() -> None:
    """A non-image MIME (pdf) is rejected with 422 before any blob write."""
    r = requests.post(
        f"{BASE_URL}{PHOTOS_PATH.format(student_id=uuid.uuid4())}",
        params={"photo_type": "headshot"},
        files={"file": ("photo.pdf", b"%PDF-1.4 fake", "application/pdf")},
        headers=make_auth_headers("principal"),
        timeout=10,
    )
    assert r.status_code == 422
    body = r.json()
    assert body["success"] is False
    assert body["error"]["code"] == "VALIDATION_ERROR"


def test_upload_oversized_422() -> None:
    """A file over the 5 MB cap is rejected with 422 (no blob write)."""
    oversized = b"\xff\xd8\xff\xe0" + b"\x00" * (5 * 1024 * 1024)
    r = requests.post(
        f"{BASE_URL}{PHOTOS_PATH.format(student_id=uuid.uuid4())}",
        params={"photo_type": "headshot"},
        files={"file": ("photo.jpg", oversized, "image/jpeg")},
        headers=make_auth_headers("principal"),
        timeout=30,
    )
    assert r.status_code == 422
    body = r.json()
    assert body["success"] is False
    assert body["error"]["code"] == "VALIDATION_ERROR"


# --- SAS happy path + roster flags + parent visibility -----------------------


def _assert_read_only_sas(url: str) -> None:
    """Shared SAS assertions (mirrors QA-03): https Azure Blob URL, read-only,
    ~1 hour expiry."""
    parsed = urlparse(url)
    assert parsed.scheme == "https"
    # blobs.py builds the host as <account>.<EndpointSuffix> (suffix defaults
    # to core.windows.net), so accept the classic Azure Storage endpoint form.
    assert parsed.netloc.endswith(".core.windows.net")
    assert "/ppls-docs/" in parsed.path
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


def test_get_photos_returns_sas_urls(student_with_headshot) -> None:
    """Principal gets 200: read-only SAS URL for the headshot, null full-body,
    ~1h expiry — and the roster flags agree."""
    _guardian_id, student_id, _oid = student_with_headshot
    r = requests.get(
        f"{BASE_URL}{PHOTOS_PATH.format(student_id=student_id)}",
        headers=make_auth_headers("principal"),
        timeout=10,
    )
    assert r.status_code == 200
    body = r.json()
    assert body["success"] is True
    assert body["request_id"]
    data = body["data"]
    _assert_read_only_sas(data["headshot_url"])
    assert data["fullbody_url"] is None
    exp = datetime.fromisoformat(data["expires_at"])
    exp_delta = (exp - datetime.now(UTC)).total_seconds()
    assert 2700 < exp_delta <= 3660

    # The Student Bios roster carries the matching photo flags.
    rr = requests.get(
        f"{BASE_URL}/v1/admissions/students",
        headers=make_auth_headers("principal"),
        timeout=10,
    )
    assert rr.status_code == 200
    row = next(
        (row for row in rr.json()["data"] if row["student_id"] == str(student_id)),
        None,
    )
    assert row is not None, "QA12 student missing from the Student Bios roster"
    assert row["has_headshot"] is True
    assert row["has_fullbody"] is False


def test_parent_sees_own_child_photos(student_with_headshot) -> None:
    """An Enrolled Parent whose oid matches the guardian sees the photos."""
    _guardian_id, student_id, entra_user_id = student_with_headshot
    r = requests.get(
        f"{BASE_URL}{PHOTOS_PATH.format(student_id=student_id)}",
        headers=make_auth_headers("enrolled_parent", oid=entra_user_id),
        timeout=10,
    )
    assert r.status_code == 200
    data = r.json()["data"]
    _assert_read_only_sas(data["headshot_url"])


def test_parent_cannot_see_other_child_photos(student_with_headshot) -> None:
    """A parent whose oid does NOT match the guardian gets 404 (not 403 —
    the student is simply not visible, same as if it did not exist)."""
    _guardian_id, student_id, _entra_user_id = student_with_headshot
    r = requests.get(
        f"{BASE_URL}{PHOTOS_PATH.format(student_id=student_id)}",
        headers=make_auth_headers("enrolled_parent"),  # random oid
        timeout=10,
    )
    assert r.status_code == 404
    body = r.json()
    assert body["success"] is False
    assert body["error"]["code"] == "NOT_FOUND"