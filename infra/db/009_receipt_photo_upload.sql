-- =============================================================================
-- PPLS-CARE — 009: receipt photo upload (BIR paper receipts)
--
-- PPLS official receipts are BIR-issued paper receipts — the system no longer
-- generates receipt PDFs. Staff photograph the paper receipt handed to the
-- guardian and upload the photo (POST /v1/billing/payments/{id}/receipt); the
-- image bytes live in the private `ppls-receipts` container under
-- receipts/{payment_id}.{jpg|png|webp} and `receipt_blob_path` (added in
-- 002_billing.sql) holds the blob:// URI. These two columns record who
-- uploaded the photo and when. Nullable: payments verified before this
-- migration simply have no receipt photo on file.
--
-- Idempotent: ADD COLUMN IF NOT EXISTS — re-runs are no-ops.
--
-- Apply with:  powershell -File infra/db/apply_seed.ps1
--   (or:  Get-Content -Raw infra/db/009_receipt_photo_upload.sql |
--         docker exec -i ppls-postgres psql -v ON_ERROR_STOP=1 -U ppls -d ppls_care)
-- =============================================================================

ALTER TABLE billing.payments
    ADD COLUMN IF NOT EXISTS receipt_uploaded_by VARCHAR(128),
    ADD COLUMN IF NOT EXISTS receipt_uploaded_at TIMESTAMPTZ;