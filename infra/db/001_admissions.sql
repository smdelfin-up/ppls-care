-- =============================================================================
-- PPLS-CARE — P-1.1: admissions schema DDL (PostgreSQL 16)
-- Source: is295.pdf "Isolated PostgreSQL Schema Specifications" (admissions).
-- Idempotent: every statement is safe to re-run.
-- Domain rules: UUID PKs, immutable TIMESTAMPTZ, NO cross-schema references.
-- =============================================================================

CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE SCHEMA IF NOT EXISTS admissions;

-- Guardians (parents) linked to Entra External ID identities.
CREATE TABLE IF NOT EXISTS admissions.guardians (
    guardian_id   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    entra_user_id VARCHAR(128) UNIQUE NOT NULL,
    full_name     VARCHAR(150) NOT NULL,
    mobile_no     VARCHAR(20)  NOT NULL,
    email         VARCHAR(150) NOT NULL,
    relationship  VARCHAR(50)  NOT NULL DEFAULT 'Parent',
    created_at    TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

-- Public inquiry intake. Lead lifecycle:
--   New Inquiry -> School Tour -> Pending Docs -> Enrolled | Withdrawn
CREATE TABLE IF NOT EXISTS admissions.inquiry_leads (
    lead_id      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    child_name   VARCHAR(150) NOT NULL,
    child_dob    DATE         NOT NULL,
    target_level VARCHAR(50)  NOT NULL,
    parent_name  VARCHAR(150) NOT NULL,
    contact_no   VARCHAR(20)  NOT NULL,
    email        VARCHAR(150),
    lead_status  VARCHAR(30)  NOT NULL DEFAULT 'New Inquiry'
        CHECK (lead_status IN (
            'New Inquiry', 'School Tour', 'Pending Docs',
            'Enrolled', 'Withdrawn'
        )),
    created_at   TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at   TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

-- Enrolled students. enrollment_status: Active / Inactive / Graduated / Withdrawn.
CREATE TABLE IF NOT EXISTS admissions.students (
    student_id        UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    lead_id           UUID UNIQUE REFERENCES admissions.inquiry_leads(lead_id)
                        ON DELETE SET NULL,
    guardian_id       UUID NOT NULL REFERENCES admissions.guardians(guardian_id)
                        ON DELETE RESTRICT,
    full_name         VARCHAR(150) NOT NULL,
    dob               DATE         NOT NULL,
    level_enrolled    VARCHAR(50)  NOT NULL,
    enrollment_status VARCHAR(30)  NOT NULL DEFAULT 'Active'
        CHECK (enrollment_status IN ('Active', 'Inactive', 'Graduated', 'Withdrawn')),
    enrolled_at       TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

-- Document records; the file itself lives in Azure Blob Storage (blob_path).
CREATE TABLE IF NOT EXISTS admissions.student_docs (
    doc_id        UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    student_id    UUID NOT NULL REFERENCES admissions.students(student_id)
                    ON DELETE CASCADE,
    doc_type      VARCHAR(60)  NOT NULL,
    blob_path     VARCHAR(255) NOT NULL,
    verified_flag BOOLEAN      NOT NULL DEFAULT FALSE,
    uploaded_at   TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);
