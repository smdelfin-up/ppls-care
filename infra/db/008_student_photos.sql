-- =============================================================================
-- PPLS-CARE — 008: student photos (headshot + full body)
--
-- Adds the two nullable photo path columns on admissions.students. The image
-- bytes live in the private blob container under students/{student_id}/...;
-- these columns hold the blob:// URI (NULL until a photo is uploaded). They
-- surface as SAS URLs on GET /v1/admissions/students/{id}/photos and as the
-- has_headshot / has_fullbody flags on the Student Bios roster
-- (GET /v1/admissions/students). Nullable: every student enrolled before this
-- migration simply has no photo on file.
--
-- Idempotent: ADD COLUMN IF NOT EXISTS — re-runs are no-ops.
--
-- Apply with:  powershell -File infra/db/apply_seed.ps1
--   (or:  Get-Content -Raw infra/db/008_student_photos.sql |
--         docker exec -i ppls-postgres psql -v ON_ERROR_STOP=1 -U ppls -d ppls_care)
-- =============================================================================

ALTER TABLE admissions.students
    ADD COLUMN IF NOT EXISTS headshot_path VARCHAR(255),
    ADD COLUMN IF NOT EXISTS fullbody_path VARCHAR(255);