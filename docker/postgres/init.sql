-- PPLS-CARE PostgreSQL 16 DDL (manuscript, Isolated PostgreSQL Schema Specifications).
-- UUID primary keys, NUMERIC(10,2) financial precision, immutable timestamps.
-- Each service connects through a least-privilege role restricted to its own schema.

CREATE EXTENSION IF NOT EXISTS "pgcrypto";

-- ============ admissions schema ============
CREATE SCHEMA IF NOT EXISTS admissions;

CREATE TABLE admissions.guardians (
    guardian_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    entra_user_id VARCHAR(128) UNIQUE NOT NULL,
    full_name VARCHAR(150) NOT NULL,
    mobile_no VARCHAR(20) NOT NULL,
    email VARCHAR(150) NOT NULL,
    relationship VARCHAR(50) NOT NULL DEFAULT 'Parent',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE admissions.inquiry_leads (
    lead_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    child_name VARCHAR(150) NOT NULL,
    child_dob DATE NOT NULL,
    target_level VARCHAR(50) NOT NULL,
    parent_name VARCHAR(150) NOT NULL,
    contact_no VARCHAR(20) NOT NULL,
    email VARCHAR(150),
    lead_status VARCHAR(30) NOT NULL DEFAULT 'New Inquiry'
    CHECK (lead_status IN (
        'New Inquiry', 'School Tour', 'Pending Docs',
        'Enrolled', 'Withdrawn'
    )),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE admissions.students (
    student_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    lead_id UUID UNIQUE REFERENCES admissions.inquiry_leads(lead_id)
        ON DELETE SET NULL,
    guardian_id UUID NOT NULL REFERENCES admissions.guardians(guardian_id)
        ON DELETE RESTRICT,
    full_name VARCHAR(150) NOT NULL,
    dob DATE NOT NULL,
    level_enrolled VARCHAR(50) NOT NULL,
    enrollment_status VARCHAR(30) NOT NULL DEFAULT 'Active'
    CHECK (enrollment_status IN ('Active', 'Inactive', 'Graduated', 'Withdrawn')),
    enrolled_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE admissions.student_docs (
    doc_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    student_id UUID NOT NULL REFERENCES admissions.students(student_id)
        ON DELETE CASCADE,
    doc_type VARCHAR(60) NOT NULL,
    blob_path VARCHAR(255) NOT NULL,
    verified_flag BOOLEAN NOT NULL DEFAULT FALSE,
    uploaded_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ============ billing schema ============
CREATE SCHEMA IF NOT EXISTS billing;

CREATE TABLE billing.fee_schedules (
    fee_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    school_year VARCHAR(20) NOT NULL,
    level_name VARCHAR(50) NOT NULL,
    tuition_amount NUMERIC(10,2) NOT NULL CHECK (tuition_amount >= 0),
    sibling_disc_pct NUMERIC(5,2) NOT NULL DEFAULT 0.00
    CHECK (sibling_disc_pct BETWEEN 0 AND 100),
    UNIQUE (school_year, level_name)
);

CREATE TABLE billing.student_ledgers (
    ledger_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    student_ref_id UUID NOT NULL,
    fee_id UUID NOT NULL REFERENCES billing.fee_schedules(fee_id)
        ON DELETE RESTRICT,
    total_due NUMERIC(10,2) NOT NULL CHECK (total_due >= 0),
    balance NUMERIC(10,2) NOT NULL CHECK (balance >= 0),
    ledger_status VARCHAR(25) NOT NULL DEFAULT 'Open'
    CHECK (ledger_status IN ('Open', 'Partially Paid', 'Paid', 'Overdue')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE billing.payments (
    payment_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    ledger_id UUID NOT NULL REFERENCES billing.student_ledgers(ledger_id)
        ON DELETE RESTRICT,
    amount_paid NUMERIC(10,2) NOT NULL CHECK (amount_paid > 0),
    payment_channel VARCHAR(30) NOT NULL
    CHECK (payment_channel IN ('Cash', 'GCash', 'Maya', 'Bank Transfer')),
    reference_no VARCHAR(100),
    proof_blob_url VARCHAR(255),
    verification_sts VARCHAR(20) NOT NULL DEFAULT 'Pending'
    CHECK (verification_sts IN ('Pending', 'Verified', 'Rejected')),
    verified_by VARCHAR(128),
    paid_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE billing.expenses (
    expense_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    category VARCHAR(60) NOT NULL,
    description VARCHAR(255) NOT NULL,
    amount NUMERIC(10,2) NOT NULL CHECK (amount > 0),
    expense_date DATE NOT NULL,
    recorded_by VARCHAR(128) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ============ engagement schema ============
CREATE SCHEMA IF NOT EXISTS engagement;

CREATE TABLE engagement.announcements (
    announcement_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    title VARCHAR(200) NOT NULL,
    body TEXT NOT NULL,
    target_audience VARCHAR(50) NOT NULL DEFAULT 'All Parents',
    posted_by_role VARCHAR(50) NOT NULL,
    published_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE engagement.parent_feedback (
    feedback_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    guardian_ref_id UUID NOT NULL,
    category VARCHAR(50) NOT NULL DEFAULT 'Inquiry',
    message TEXT NOT NULL,
    status VARCHAR(25) NOT NULL DEFAULT 'Open'
    CHECK (status IN ('Open', 'Answered', 'Closed')),
    admin_reply TEXT,
    submitted_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
