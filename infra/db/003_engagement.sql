-- =============================================================================
-- PPLS-CARE — P-1.3: engagement schema DDL (PostgreSQL 16)
-- Source: is295.pdf "Isolated PostgreSQL Schema Specifications" (engagement).
-- Idempotent: every statement is safe to re-run.
-- Domain rules:
--   * parent_feedback.guardian_ref_id is a PLAIN UUID — cross-domain reference
--     to admissions.guardians, deliberately NOT a foreign key.
--   * Announcement audiences: 'All Parents' plus per-level (e.g. 'Kinder 1').
-- =============================================================================

CREATE SCHEMA IF NOT EXISTS engagement;

-- School announcements broadcast to a target audience.
CREATE TABLE IF NOT EXISTS engagement.announcements (
    announcement_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    title           VARCHAR(200) NOT NULL,
    body            TEXT         NOT NULL,
    target_audience VARCHAR(50)  NOT NULL DEFAULT 'All Parents',
    posted_by_role  VARCHAR(50)  NOT NULL,
    published_at    TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

-- Event Grid delivery dedup (P-5.6): one row per consumed event id so a
-- re-delivered event never triggers a second notification.
CREATE TABLE IF NOT EXISTS engagement.processed_events (
    event_id     UUID         PRIMARY KEY,
    event_type  VARCHAR(100) NOT NULL,
    processed_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Parent feedback / inquiries. status: Open / Answered / Closed.
CREATE TABLE IF NOT EXISTS engagement.parent_feedback (
    feedback_id   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    guardian_ref_id UUID NOT NULL,
    category      VARCHAR(50)  NOT NULL DEFAULT 'Inquiry',
    message       TEXT         NOT NULL,
    status        VARCHAR(25)  NOT NULL DEFAULT 'Open'
        CHECK (status IN ('Open', 'Answered', 'Closed')),
    admin_reply   TEXT,
    submitted_at  TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);
