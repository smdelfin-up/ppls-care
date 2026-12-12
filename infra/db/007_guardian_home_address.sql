-- =============================================================================
-- PPLS-CARE — 007: guardians.home_address (nullable)
--
-- Adds the guardian's home address, shown on the Guardians roster record
-- card (GET /v1/admissions/guardians -> Guardian.home_address) and in the
-- Student Bios guardian block (GET /v1/admissions/students ->
-- StudentBio.guardian_home_address). Nullable: guardians created through
-- the enroll flow before this migration (and any whose address was never
-- captured) simply have no address on file.
--
-- Idempotent: ADD COLUMN IF NOT EXISTS + backfill UPDATEs guarded by
-- "home_address IS NULL" so re-runs never overwrite real data.
--
-- Apply with:  powershell -File infra/db/apply_seed.ps1
--   (or:  Get-Content -Raw infra/db/007_guardian_home_address.sql |
--         docker exec -i ppls-postgres psql -v ON_ERROR_STOP=1 -U ppls -d ppls_care)
-- =============================================================================

ALTER TABLE admissions.guardians
    ADD COLUMN IF NOT EXISTS home_address VARCHAR(250);

-- Backfill the seeded demo guardians (block 01 of 006_seed.sql) so testers
-- see addresses out of the box. Only fills NULLs.
UPDATE admissions.guardians
   SET home_address = '12 Sampaguita St., Bagong Ilog, Pasig City'
 WHERE guardian_id = '00000000-0000-4000-8000-000000000001'
   AND home_address IS NULL;

UPDATE admissions.guardians
   SET home_address = '48 Mabini Ave., Santa Ana, Pasig City'
 WHERE guardian_id = '00000000-0000-4000-8000-000000000002'
   AND home_address IS NULL;

UPDATE admissions.guardians
   SET home_address = '7 Gumamela St., Maybunga, Pasig City'
 WHERE guardian_id = '00000000-0000-4000-8000-000000000003'
   AND home_address IS NULL;