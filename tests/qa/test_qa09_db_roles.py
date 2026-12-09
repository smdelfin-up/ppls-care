"""QA-09 — Least-privilege DB roles: each service role confined to its own schema.

Acceptance (tests/qa/README.md — QA-09):
  * each role confined to its own schema
  * cross-schema access denied

This is a DB-level test (no HTTP service): it connects to Postgres directly
as each LOGIN role created by ``infra/db/004_roles.sql``
(``admissions_svc_role``, ``billing_svc_role``, ``engagement_svc_role``) and
asserts that the role can read/write its own schema while any cross-schema
access raises ``InsufficientPrivilegeError`` (SQLSTATE 42501,
"permission denied for schema ...").

Requires a PG16 database seeded with the schema DDL (``infra/db/001..003``)
and the roles (``infra/db/004_roles.sql``), plus the role passwords
``ADMISSIONS_SVC_PASSWORD`` / ``BILLING_SVC_PASSWORD`` /
``ENGAGEMENT_SVC_PASSWORD`` (the CI workflow sets all of these). Skips when
``DATABASE_URL`` is unset, a role password is missing, or Postgres is
unreachable; fails under ``PPLS_QA_REQUIRE_LIVE=1``.

Run: python -m pytest tests/qa/test_qa09_db_roles.py -v
"""

import asyncio
import os
import socket
import uuid
from datetime import date
from urllib.parse import urlparse

import asyncpg
import pytest

REQUIRE_LIVE = os.environ.get("PPLS_QA_REQUIRE_LIVE", "").lower() in ("1", "true", "yes")

# role -> (own schema, password env var) — mirrors infra/db/004_roles.sql.
ROLES = {
    "admissions_svc_role": ("admissions", "ADMISSIONS_SVC_PASSWORD"),
    "billing_svc_role": ("billing", "BILLING_SVC_PASSWORD"),
    "engagement_svc_role": ("engagement", "ENGAGEMENT_SVC_PASSWORD"),
}

# Per-schema write probe: a standalone row (no cross-schema FKs) that the
# owning role may INSERT/DELETE and that foreign roles must not touch.
OWN_PROBES = {
    "admissions": {
        "table": "admissions.inquiry_leads",
        "id_col": "lead_id",
        "insert": (
            "INSERT INTO admissions.inquiry_leads"
            " (child_name, child_dob, target_level, parent_name, contact_no)"
            " VALUES ($1, $2, $3, $4, $5) RETURNING lead_id"
        ),
        "args": ("QA-09 child", date(2020, 1, 1), "Kinder 1", "QA-09 parent", "09170000000"),
    },
    "billing": {
        "table": "billing.expenses",
        "id_col": "expense_id",
        "insert": (
            "INSERT INTO billing.expenses"
            " (category, description, amount, expense_date, recorded_by)"
            " VALUES ($1, $2, $3, $4, $5) RETURNING expense_id"
        ),
        "args": ("Utilities", "QA-09: test expense", 10.00, date(2026, 1, 1), "qa09"),
    },
    "engagement": {
        "table": "engagement.parent_feedback",
        "id_col": "feedback_id",
        "insert": (
            "INSERT INTO engagement.parent_feedback (guardian_ref_id, category, message)"
            " VALUES ($1, $2, $3) RETURNING feedback_id"
        ),
        "args": (uuid.uuid4(), "Inquiry", "QA-09: test feedback"),
    },
}


def _reachable(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=2):
            return True
    except OSError:
        return False


@pytest.fixture(scope="module")
def db_target():
    """Host/port/db parsed from DATABASE_URL; skip (or fail in CI) without it."""
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        if REQUIRE_LIVE:
            pytest.fail("DATABASE_URL is not set (required in CI).")
        pytest.skip("DATABASE_URL not set; skipping DB role test.")
    parsed = urlparse(database_url)
    host = parsed.hostname or "localhost"
    port = parsed.port or 5432
    if not _reachable(host, port):
        if REQUIRE_LIVE:
            pytest.fail(f"Postgres is not reachable at {host}:{port} (required in CI).")
        pytest.skip(f"Postgres not reachable at {host}:{port}; start it to run this test.")
    db = (parsed.path or "/ppls_care").lstrip("/")
    return host, port, db


@pytest.fixture(params=sorted(ROLES))
def role_env(request, db_target):
    """(role, dsn) per service role; skip (or fail in CI) without its password."""
    role = request.param
    host, port, db = db_target
    password = os.environ.get(ROLES[role][1])
    if not password:
        if REQUIRE_LIVE:
            pytest.fail(f"{ROLES[role][1]} is not set (required in CI).")
        pytest.skip(f"{ROLES[role][1]} not set; apply infra/db/004_roles.sql first.")
    return role, f"postgresql://{role}:{password}@{host}:{port}/{db}"


def test_role_can_read_own_schema(role_env):
    role, dsn = role_env
    table = OWN_PROBES[ROLES[role][0]]["table"]

    async def _go():
        conn = await asyncpg.connect(dsn)
        try:
            return await conn.fetchval(f"SELECT count(*) FROM {table}")
        finally:
            await conn.close()

    count = asyncio.run(_go())
    assert isinstance(count, int) and count >= 0


def test_role_can_write_own_schema(role_env):
    role, dsn = role_env
    probe = OWN_PROBES[ROLES[role][0]]

    async def _go():
        conn = await asyncpg.connect(dsn)
        try:
            new_id = await conn.fetchval(probe["insert"], *probe["args"])
            assert new_id is not None
            where = f"WHERE {probe['id_col']} = $1"
            count_sql = f"SELECT count(*) FROM {probe['table']} {where}"
            assert await conn.fetchval(count_sql, new_id) == 1
            await conn.execute(f"DELETE FROM {probe['table']} {where}", new_id)
            assert await conn.fetchval(count_sql, new_id) == 0
        finally:
            await conn.close()

    asyncio.run(_go())


def test_role_cannot_read_foreign_schemas(role_env):
    role, dsn = role_env
    own = ROLES[role][0]
    foreign = [schema for schema in OWN_PROBES if schema != own]

    async def _go():
        conn = await asyncpg.connect(dsn)
        try:
            for schema in foreign:
                table = OWN_PROBES[schema]["table"]
                with pytest.raises(asyncpg.InsufficientPrivilegeError):
                    await conn.fetch(f"SELECT * FROM {table} LIMIT 1")
        finally:
            await conn.close()

    asyncio.run(_go())


def test_role_cannot_write_foreign_schemas(role_env):
    role, dsn = role_env
    own = ROLES[role][0]
    foreign = [schema for schema in OWN_PROBES if schema != own]

    async def _go():
        conn = await asyncpg.connect(dsn)
        try:
            for schema in foreign:
                probe = OWN_PROBES[schema]
                with pytest.raises(asyncpg.InsufficientPrivilegeError):
                    await conn.execute(probe["insert"], *probe["args"])
        finally:
            await conn.close()

    asyncio.run(_go())
