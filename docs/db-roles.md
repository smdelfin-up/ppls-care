# PPLS-CARE — Least-Privilege DB Roles

One PostgreSQL 16 server, three isolated schemas, one LOGIN role per service.
Each role can read/write **only its own schema**; cross-schema access is denied
(verified by QA-09, `tests/qa/test_qa09_db_roles.py`).

## Role → schema mapping

| Role | Schema | Privileges |
|---|---|---|
| `admissions_svc_role` | `admissions` | `USAGE` on schema; `SELECT, INSERT, UPDATE, DELETE` on all tables |
| `billing_svc_role` | `billing` | `USAGE` on schema; `SELECT, INSERT, UPDATE, DELETE` on all tables |
| `engagement_svc_role` | `engagement` | `USAGE` on schema; `SELECT, INSERT, UPDATE, DELETE` on all tables |

- No role is granted any privilege on another schema.
- `PUBLIC` has no `USAGE` on any of the three schemas.
- Cross-domain references are plain UUID columns (e.g.
  `billing.student_ledgers.student_ref_id`), never foreign keys.

## Applying

```sh
# Passwords from environment (Key Vault in production; see infra/modules/keyvault.bicep).
ADMISSIONS_SVC_PASSWORD=... \
BILLING_SVC_PASSWORD=... \
ENGAGEMENT_SVC_PASSWORD=... \
psql -h <host> -U <admin> -d ppls_care -v ON_ERROR_STOP=1 -f infra/db/004_roles.sql
```

The script is idempotent: existing roles get their password updated, grants are
re-applied.

## Verifying (QA-09)

```sql
-- as admissions_svc_role:
SELECT count(*) FROM admissions.inquiry_leads;  -- OK
SELECT * FROM billing.payments;                 -- ERROR: permission denied for schema billing
```
