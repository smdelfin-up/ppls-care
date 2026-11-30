-- =============================================================================
-- PPLS-CARE — P-3.4: relax inquiry_leads for public intake (idempotent)
--
-- The public inquiry form (openapi/admissions.yaml, InquiryCreate) collects
-- only the parent's name, contact number, referral source, and level of
-- interest. Child details (child_name, child_dob) are captured during
-- follow-up, so the NOT NULL constraints introduced in 001_admissions.sql
-- are relaxed, and the referral source column is added so the value is not
-- discarded at intake.
-- =============================================================================

ALTER TABLE admissions.inquiry_leads
    ALTER COLUMN child_name DROP NOT NULL,
    ALTER COLUMN child_dob DROP NOT NULL;

ALTER TABLE admissions.inquiry_leads
    ADD COLUMN IF NOT EXISTS source VARCHAR(60);
