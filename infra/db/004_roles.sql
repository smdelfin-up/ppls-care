-- =============================================================================
-- PPLS-CARE — P-1.4: least-privilege DB roles + grants (PostgreSQL 16)
-- Idempotent: safe to re-run (roles are created or password-updated).
--
-- Each service connects through a LOGIN role restricted to its own schema:
--   admissions_svc_role  -> admissions.*
--   billing_svc_role     -> billing.*
--   engagement_svc_role  -> engagement.*
-- Cross-schema access is denied by default on PostgreSQL 15+ schemas and is
-- granted nowhere, with one minimal exception: billing_svc_role gets read-only
-- access to admissions.students/guardians for the ledger owner check (see the
-- "Cross-schema exception" block below).
--
-- Role passwords come from the environment (Key Vault in production,
-- docker/env for local dev). Run with, e.g.:
--   ADMISSIONS_SVC_PASSWORD=... BILLING_SVC_PASSWORD=... \
--   ENGAGEMENT_SVC_PASSWORD=... psql -f 004_roles.sql
-- =============================================================================

-- Pull role passwords from the environment (required; fails fast if unset).
\getenv ADMISSIONS_SVC_PASSWORD ADMISSIONS_SVC_PASSWORD
\getenv BILLING_SVC_PASSWORD BILLING_SVC_PASSWORD
\getenv ENGAGEMENT_SVC_PASSWORD ENGAGEMENT_SVC_PASSWORD

-- Pass the passwords into the session so the DO block can read them
-- (psql does not interpolate variables inside dollar-quoted strings).
SELECT set_config('ppls.svc_passwords.admissions', :'ADMISSIONS_SVC_PASSWORD', false);
SELECT set_config('ppls.svc_passwords.billing', :'BILLING_SVC_PASSWORD', false);
SELECT set_config('ppls.svc_passwords.engagement', :'ENGAGEMENT_SVC_PASSWORD', false);

DO $roles$
DECLARE
  adm_pw  text := current_setting('ppls.svc_passwords.admissions');
  bill_pw text := current_setting('ppls.svc_passwords.billing');
  eng_pw  text := current_setting('ppls.svc_passwords.engagement');
BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'admissions_svc_role') THEN
    EXECUTE format('CREATE ROLE admissions_svc_role LOGIN PASSWORD %L', adm_pw);
  ELSE
    EXECUTE format('ALTER ROLE admissions_svc_role PASSWORD %L', adm_pw);
  END IF;

  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'billing_svc_role') THEN
    EXECUTE format('CREATE ROLE billing_svc_role LOGIN PASSWORD %L', bill_pw);
  ELSE
    EXECUTE format('ALTER ROLE billing_svc_role PASSWORD %L', bill_pw);
  END IF;

  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'engagement_svc_role') THEN
    EXECUTE format('CREATE ROLE engagement_svc_role LOGIN PASSWORD %L', eng_pw);
  ELSE
    EXECUTE format('ALTER ROLE engagement_svc_role PASSWORD %L', eng_pw);
  END IF;
END
$roles$;

-- Schema usage + table DML, own schema only.
GRANT USAGE ON SCHEMA admissions TO admissions_svc_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA admissions TO admissions_svc_role;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA admissions TO admissions_svc_role;
ALTER DEFAULT PRIVILEGES IN SCHEMA admissions
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO admissions_svc_role;

GRANT USAGE ON SCHEMA billing TO billing_svc_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA billing TO billing_svc_role;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA billing TO billing_svc_role;
ALTER DEFAULT PRIVILEGES IN SCHEMA billing
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO billing_svc_role;

-- ---------------------------------------------------------------------------
-- Cross-schema exception: billing-svc's ledger owner check
-- (GET /v1/billing/ledgers/{student_ref_id}) joins admissions.students +
-- admissions.guardians to verify the parent (JWT oid == guardians.entra_user_id)
-- owns the student before returning the ledger. Minimal read-only grant;
-- every other cross-schema privilege stays denied.
-- ---------------------------------------------------------------------------
GRANT USAGE ON SCHEMA admissions TO billing_svc_role;
GRANT SELECT ON admissions.students TO billing_svc_role;
GRANT SELECT ON admissions.guardians TO billing_svc_role;

GRANT USAGE ON SCHEMA engagement TO engagement_svc_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA engagement TO engagement_svc_role;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA engagement TO engagement_svc_role;
ALTER DEFAULT PRIVILEGES IN SCHEMA engagement
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO engagement_svc_role;

-- Explicitly revoke any PUBLIC schema usage so cross-schema access stays denied.
REVOKE USAGE ON SCHEMA admissions FROM PUBLIC;
REVOKE USAGE ON SCHEMA billing FROM PUBLIC;
REVOKE USAGE ON SCHEMA engagement FROM PUBLIC;
