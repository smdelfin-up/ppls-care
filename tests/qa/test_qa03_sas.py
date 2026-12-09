"""QA-03 — SAS URL test (P-9.3).

Verifies the read-only SAS download endpoint of the admissions service:

    GET /v1/admissions/leads/documents/{document_id}/download

The endpoint (``routers/leads.py``) is Principal/Admin-only, looks up a
``Document`` row, and returns a **read-only** Azure Blob SAS URL valid for
**one hour** (``shared/ppls_core/blobs.py``). SAS generation is a pure,
local computation — no Azure network call is made — so the test only needs
the ``Document`` row to exist in Postgres.

Because the upload endpoint (``POST .../documents``) performs a real Azure
blob PUT (which fails against the CI dummy connection string), the fixture
inserts the ``Document`` row **directly** into Postgres instead.

NOTE (known schema gap): ``infra/db/001_admissions.sql`` does not create
``admissions.documents`` (the ``Document`` ORM model targets it), and the
model's ``child_id`` FK references ``admissions.children`` (also absent; the
DDL has ``admissions.students``). To stay self-contained, the fixture creates
``admissions.documents`` (matching the ORM columns, with ``child_id`` as a
plain UUID) and cleans it up afterwards.
"""
from __future__ import annotations

import asyncio
import os
import socket
import uuid
from datetime import UTC, datetime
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

DOWNLOAD_PATH = "/v1/admissions/leads/documents/{doc_id}/download"


def make_jwt(role: str) -> str:
    """Mint a locally-signed JWT for the given role.

    ``get_current_user`` decodes with ``verify_signature=False`` (the gateway
    verifies signatures upstream), checking only ``aud``/``exp``/``roles`` — so
    a locally signed token is sufficient for the live test.
    """
    return jwt.encode(
        {
            "aud": JWT_AUDIENCE,
            "roles": [role],
            "oid": str(uuid.uuid4()),
            "exp": int(datetime.now(UTC).timestamp()) + 3600,
        },
        "qa03-test-signing-key",
        algorithm="HS256",
    )


def make_auth_headers(role: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {make_jwt(role)}"}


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
def document_id():
    """Insert a guardian + a document row directly (bypassing the network
    blob upload) so the SAS endpoint has a row to look up.

    Creates ``admissions.documents`` if missing (see module docstring) and
    cleans up the rows + table afterwards.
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

    async def _setup() -> tuple[uuid.UUID, uuid.UUID]:
        engine = create_async_engine(database_url)
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "CREATE TABLE IF NOT EXISTS admissions.documents ("
                    "document_id   UUID PRIMARY KEY DEFAULT gen_random_uuid(),"
                    "guardian_id   UUID NOT NULL REFERENCES admissions.guardians(guardian_id) ON DELETE CASCADE,"
                    "child_id      UUID NULL,"
                    "doc_type      TEXT NOT NULL,"
                    "doc_name      TEXT NOT NULL,"
                    "file_path     TEXT NOT NULL,"
                    "file_size     INTEGER NOT NULL,"
                    "mime_type     TEXT NOT NULL,"
                    "academic_year TEXT NULL,"
                    "semester      TEXT NULL,"
                    "is_current    BOOLEAN NOT NULL DEFAULT true,"
                    "created_at    TIMESTAMPTZ NOT NULL DEFAULT now()"
                    ")"
                )
            )
            guardian_id = (
                await conn.execute(
                    text(
                        "INSERT INTO admissions.guardians "
                        "(entra_user_id, full_name, mobile_no, email) "
                        "VALUES (:e, :f, :m, :em) RETURNING guardian_id"
                    ),
                    {
                        "e": f"qa03-{uuid.uuid4().hex}",
                        "f": "QA03 Guardian",
                        "m": "09170000003",
                        "em": "qa03@example.com",
                    },
                )
            ).scalar_one()
            doc_id = (
                await conn.execute(
                    text(
                        "INSERT INTO admissions.documents "
                        "(guardian_id, doc_type, doc_name, file_path, file_size, mime_type) "
                        "VALUES (:g, :dt, :dn, :fp, :fs, :mt) RETURNING document_id"
                    ),
                    {
                        "g": guardian_id,
                        "dt": "Birth Certificate",
                        "dn": "Birth Certificate.pdf",
                        "fp": "admissions/qa03/birth.pdf",
                        "fs": 1234,
                        "mt": "application/pdf",
                    },
                )
            ).scalar_one()
        await engine.dispose()
        return guardian_id, doc_id

    guardian_id, doc_id = asyncio.run(_setup())
    yield doc_id

    async def _teardown() -> None:
        engine = create_async_engine(database_url)
        async with engine.begin() as conn:
            await conn.execute(
                text("DELETE FROM admissions.documents WHERE document_id = :id"),
                {"id": doc_id},
            )
            await conn.execute(
                text("DELETE FROM admissions.guardians WHERE guardian_id = :id"),
                {"id": guardian_id},
            )
            await conn.execute(text("DROP TABLE IF EXISTS admissions.documents"))
        await engine.dispose()

    asyncio.run(_teardown())


def test_healthz() -> None:
    """The admissions service is up and serving the liveness probe."""
    r = requests.get(f"{BASE_URL}/healthz", timeout=10)
    assert r.status_code == 200
    body = r.json()
    assert body["success"] is True
    assert body["data"]["status"] == "ok"


def test_download_requires_authentication() -> None:
    """No Bearer token -> 401 (auth runs before the DB lookup)."""
    r = requests.get(
        f"{BASE_URL}{DOWNLOAD_PATH.format(doc_id=uuid.uuid4())}",
        timeout=10,
    )
    assert r.status_code == 401
    body = r.json()
    assert body["success"] is False
    assert body["error"]["code"] == "UNAUTHORIZED"


def test_download_forbidden_for_non_staff(document_id: uuid.UUID) -> None:
    """A teacher (insufficient role) is denied -> 403."""
    r = requests.get(
        f"{BASE_URL}{DOWNLOAD_PATH.format(doc_id=document_id)}",
        headers=make_auth_headers("teacher"),
        timeout=10,
    )
    assert r.status_code == 403
    body = r.json()
    assert body["success"] is False
    assert body["error"]["code"] == "FORBIDDEN"


def test_missing_document_returns_404(document_id: uuid.UUID) -> None:
    """A valid principal token but a non-existent document -> 404.

    Depends on ``document_id`` so the ``admissions.documents`` table exists
    (the fixture creates it); the query uses a fresh UUID so no row matches.
    """
    r = requests.get(
        f"{BASE_URL}{DOWNLOAD_PATH.format(doc_id=uuid.uuid4())}",
        headers=make_auth_headers("principal"),
        timeout=10,
    )
    assert r.status_code == 404
    body = r.json()
    assert body["success"] is False
    assert body["error"]["code"] == "NOT_FOUND"


def test_download_returns_read_only_sas_url(document_id: uuid.UUID) -> None:
    """Principal gets 200 with a read-only Azure Blob SAS URL, ~1h expiry."""
    r = requests.get(
        f"{BASE_URL}{DOWNLOAD_PATH.format(doc_id=document_id)}",
        headers=make_auth_headers("principal"),
        timeout=10,
    )
    assert r.status_code == 200
    body = r.json()
    assert body["success"] is True
    assert body["request_id"]
    data = body["data"]

    url = data["download_url"]
    parsed = urlparse(url)
    # https Azure Blob endpoint
    assert parsed.scheme == "https"
    # blobs.py builds the host as <account>.<EndpointSuffix> (suffix defaults to
    # core.windows.net), so accept the classic Azure Storage endpoint form.
    assert parsed.netloc.endswith(".core.windows.net")
    # container present in the path
    assert "/ppls-docs/" in parsed.path

    # SAS query params
    q = parse_qs(parsed.query)
    # blobs.py signs with SAS version 2021-08-06 (shared/ppls_core/blobs.py).
    assert q["sv"] == ["2021-08-06"]
    assert "sig" in q
    assert "se" in q
    # read-only: read present, write/delete absent
    sp = q["sp"][0]
    assert "r" in sp
    assert "w" not in sp
    assert "d" not in sp

    # expiry ~1 hour in the future (se param)
    se = datetime.fromisoformat(q["se"][0])  # py3.11+ parses the trailing Z
    delta = (se - datetime.now(UTC)).total_seconds()
    assert 2700 < delta <= 3660

    # expires_at in the body agrees (~1h in the future)
    exp = datetime.fromisoformat(data["expires_at"])  # py3.11+ parses the trailing Z
    exp_delta = (exp - datetime.now(UTC)).total_seconds()
    assert 2700 < exp_delta <= 3660

