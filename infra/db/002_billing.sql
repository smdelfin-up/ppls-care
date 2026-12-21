-- =============================================================================
-- PPLS-CARE — P-1.2: billing schema DDL (PostgreSQL 16)
-- Source: is295.pdf "Isolated PostgreSQL Schema Specifications" (billing).
-- Idempotent: every statement is safe to re-run.
-- Domain rules:
--   * student_ledgers.student_ref_id is a PLAIN UUID — cross-domain reference
--     to admissions.students, deliberately NOT a foreign key.
--   * All money columns NUMERIC(10,2), non-negative checks, 2-dp precision.
-- =============================================================================

CREATE SCHEMA IF NOT EXISTS billing;

-- Tuition per school year + level. Sibling discount 0–100 (%).
CREATE TABLE IF NOT EXISTS billing.fee_schedules (
    fee_id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    school_year      VARCHAR(20)   NOT NULL,
    level_name       VARCHAR(50)   NOT NULL,
    tuition_amount   NUMERIC(10,2) NOT NULL CHECK (tuition_amount >= 0),
    sibling_disc_pct NUMERIC(5,2)  NOT NULL DEFAULT 0.00
        CHECK (sibling_disc_pct BETWEEN 0 AND 100),
    UNIQUE (school_year, level_name)
);

-- One ledger per enrolled student.
-- student_ref_id: plain UUID referencing admissions (NO cross-schema FK).
CREATE TABLE IF NOT EXISTS billing.student_ledgers (
    ledger_id    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    student_ref_id UUID NOT NULL,
    fee_id       UUID NOT NULL REFERENCES billing.fee_schedules(fee_id)
                    ON DELETE RESTRICT,
    total_due    NUMERIC(10,2) NOT NULL CHECK (total_due >= 0),
    balance      NUMERIC(10,2) NOT NULL CHECK (balance >= 0),
    ledger_status VARCHAR(25) NOT NULL DEFAULT 'Open'
        CHECK (ledger_status IN ('Open', 'Partially Paid', 'Paid', 'Overdue')),
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Proof-of-payment submissions; verification: Pending / Verified / Rejected.
CREATE TABLE IF NOT EXISTS billing.payments (
    payment_id      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    ledger_id       UUID NOT NULL REFERENCES billing.student_ledgers(ledger_id)
                        ON DELETE RESTRICT,
    amount_paid     NUMERIC(10,2) NOT NULL CHECK (amount_paid > 0),
    payment_channel VARCHAR(30) NOT NULL
        CHECK (payment_channel IN ('Cash', 'GCash', 'Maya', 'Bank Transfer')),
    reference_no    VARCHAR(100),
    proof_blob_url  VARCHAR(255),
    verification_sts VARCHAR(20) NOT NULL DEFAULT 'Pending'
        CHECK (verification_sts IN ('Pending', 'Verified', 'Rejected')),
    verified_by     VARCHAR(128),
    paid_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    receipt_blob_path VARCHAR(255)
);

-- School expenditures for cash-flow reporting.
CREATE TABLE IF NOT EXISTS billing.expenses (
    expense_id   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    category     VARCHAR(60)   NOT NULL,
    description  VARCHAR(255)  NOT NULL,
    amount       NUMERIC(10,2) NOT NULL CHECK (amount > 0),
    expense_date DATE         NOT NULL,
    recorded_by  VARCHAR(128) NOT NULL,
    created_at   TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

-- P-4.10 migration: receipt location on payments (idempotent for
-- databases created before this column existed). Since the P-4.10 revision,
-- this holds the blob:// URI of the staff-uploaded photo of the BIR-issued
-- paper receipt (the system no longer generates receipt PDFs).
ALTER TABLE billing.payments ADD COLUMN IF NOT EXISTS receipt_blob_path VARCHAR(255);

-- P-4.10 revision migration: receipt photo upload audit columns (idempotent;
-- see also 009_receipt_photo_upload.sql).
ALTER TABLE billing.payments ADD COLUMN IF NOT EXISTS receipt_uploaded_by VARCHAR(128);
ALTER TABLE billing.payments ADD COLUMN IF NOT EXISTS receipt_uploaded_at TIMESTAMPTZ;