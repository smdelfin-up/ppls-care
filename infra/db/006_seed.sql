-- =============================================================================
-- PPLS-CARE — 006: demo/seed data for human testing (idempotent)
--
-- Purpose: give every frontend screen realistic content out of the box so
-- testers never have to create data by hand. Safe to re-run: every INSERT
-- uses a deterministic UUID primary key + ON CONFLICT DO NOTHING, so a second
-- run is a no-op and never duplicates or overwrites rows created via the UI.
--
-- Apply with:  powershell -File infra/db/apply_seed.ps1
--   (or:  Get-Content -Raw infra/db/006_seed.sql |
--         docker exec -i ppls-postgres psql -v ON_ERROR_STOP=1 -U ppls -d ppls_care)
--
-- Conventions
--   * Deterministic UUIDs: 00000000-0000-4000-8000-0000000000NN.
--     Blocks: 01 guardians, 02 leads, 03 students, 04 fee schedules,
--             05 ledgers, 06 payments, 07 expenses, 08 announcements,
--             09 feedback, 10 student_docs, 11 documents (upload shim).
--   * Guardian G1 uses entra_user_id = 'dev-user' — the oid of the frontend's
--     default dev token (mintDevToken). The default "enrolled_parent" dev
--     token therefore owns student S1's ledger (GET /v1/billing/ledgers/{S1}
--     and POST /v1/billing/payments/proof succeed out of the box).
--   * Ledger balances are internally consistent:
--         balance = total_due - SUM(payments with verification_sts='Verified')
--     so the Ledger screen, the Verify screen and Cash Flow all agree.
--   * Recent-dated rows use CURRENT_DATE - N days so the Cash Flow default
--     window (1st of month -> today) and the Verify Payments queue stay
--     populated whenever the seed is applied.
--   * Per-role test credentials + prebuilt parent JWTs:
--     docs/seed_test_credentials.md
-- =============================================================================

BEGIN;

-- ---------------------------------------------------------------------------
-- admissions.guardians (block 01)
-- G1 is the "dev parent": entra_user_id 'dev-user' matches the default dev
-- token oid, so the Ledger + payment-proof screens work without extra claims.
-- ---------------------------------------------------------------------------
-- home_address (007_guardian_home_address.sql) is included so fresh databases
-- get the demo addresses at insert time; on existing databases the 007 backfill
-- UPDATE fills them (this INSERT is a no-op there via ON CONFLICT DO NOTHING).
INSERT INTO admissions.guardians
    (guardian_id, entra_user_id, full_name, mobile_no, email, relationship,
     home_address, created_at)
VALUES
    ('00000000-0000-4000-8000-000000000001', 'dev-user', 'Maria Santos',
     '09171234567', 'maria.santos@example.com', 'Mother',
     '12 Sampaguita St., Bagong Ilog, Pasig City', '2026-05-20 08:00:00+08'),
    ('00000000-0000-4000-8000-000000000002', 'entra-ramon-cruz-002', 'Ramon Cruz',
     '09182345678', 'ramon.cruz@example.com', 'Father',
     '48 Mabini Ave., Santa Ana, Pasig City', '2026-05-21 08:00:00+08'),
    ('00000000-0000-4000-8000-000000000003', 'entra-liza-reyes-003', 'Liza Reyes',
     '09193456789', 'liza.reyes@example.com', 'Guardian',
     '7 Gumamela St., Maybunga, Pasig City', '2026-05-22 08:00:00+08')
ON CONFLICT DO NOTHING;

-- ---------------------------------------------------------------------------
-- admissions.inquiry_leads (block 02) — one per pipeline stage plus partial
-- public-intake rows (child_name/child_dob/email NULL, legitimate after
-- 005_admissions_inquiry_nullable.sql). `source` is always set: LeadOut
-- requires it.
-- ---------------------------------------------------------------------------
INSERT INTO admissions.inquiry_leads
    (lead_id, child_name, child_dob, target_level, parent_name, contact_no,
     email, lead_status, source, created_at, updated_at)
VALUES
    -- Enrolled (linked to students S1-S3 below)
    ('00000000-0000-4000-8000-000000000101', 'Sofia Santos', '2022-03-14', 'Kinder 1',
     'Maria Santos', '09171234567', 'maria.santos@example.com', 'Enrolled', 'Referral',
     '2026-05-02 09:15:00+08', '2026-06-01 10:00:00+08'),
    ('00000000-0000-4000-8000-000000000102', 'Miguel Cruz', '2021-07-02', 'Kinder 2',
     'Ramon Cruz', '09182345678', 'ramon.cruz@example.com', 'Enrolled', 'Walk-in',
     '2026-05-05 10:00:00+08', '2026-06-02 09:30:00+08'),
    ('00000000-0000-4000-8000-000000000103', 'Alonzo Reyes', '2023-01-20', 'Preschool',
     'Liza Reyes', '09193456789', 'liza.reyes@example.com', 'Enrolled', 'Facebook',
     '2026-05-08 14:20:00+08', '2026-06-03 14:00:00+08'),
    -- New Inquiry
    ('00000000-0000-4000-8000-000000000104', 'Bea Mendoza', '2022-09-10', 'Kinder 1',
     'Carlo Mendoza', '09204567890', 'carlo.mendoza@example.com', 'New Inquiry', 'Website',
     CURRENT_DATE - 2, CURRENT_DATE - 2),
    ('00000000-0000-4000-8000-000000000105', 'Dana Villanueva', '2021-11-05', 'Kinder 3',
     'Teresa Villanueva', '09215678901', 'teresa.villanueva@example.com', 'School Tour', 'Referral',
     CURRENT_DATE - 5, CURRENT_DATE - 3),
    ('00000000-0000-4000-8000-000000000106', 'Erik Bautista', '2023-04-18', 'Preschool',
     'Josie Bautista', '09226789012', 'josie.bautista@example.com', 'Pending Docs', 'Walk-in',
     CURRENT_DATE - 8, CURRENT_DATE - 1),
    ('00000000-0000-4000-8000-000000000107', 'Fiona Garcia', '2022-06-30', 'Kinder 2',
     'Miguel Garcia', '09237890123', 'miguel.garcia@example.com', 'Withdrawn', 'Website',
     CURRENT_DATE - 12, CURRENT_DATE - 4),
    -- Partial public-intake rows (legitimate after 005_admissions_inquiry_nullable.sql):
    -- child_name/child_dob/email are captured during follow-up.
    ('00000000-0000-4000-8000-000000000108', NULL, NULL, 'Kinder 1',
     'Ana Tan', '09248901234', NULL, 'New Inquiry', 'Website',
     CURRENT_DATE - 1, CURRENT_DATE - 1),
    ('00000000-0000-4000-8000-000000000109', 'Hannah Lee', NULL, 'Kinder 3',
     'Pedro Lee', '09259012345', NULL, 'School Tour', 'Facebook',
     CURRENT_DATE - 3, CURRENT_DATE - 2)
ON CONFLICT DO NOTHING;

-- ---------------------------------------------------------------------------
-- admissions.students (block 03) — enrolled children, one per Enrolled lead.
-- students.lead_id is UNIQUE: S1->L1, S2->L2, S3->L3.
-- ---------------------------------------------------------------------------
INSERT INTO admissions.students
    (student_id, lead_id, guardian_id, full_name, dob, level_enrolled,
     enrollment_status, enrolled_at)
VALUES
    ('00000000-0000-4000-8000-000000000201', '00000000-0000-4000-8000-000000000101',
     '00000000-0000-4000-8000-000000000001', 'Sofia Santos', '2022-03-14', 'Kinder 1',
     'Active', '2026-06-01 10:00:00+08'),
    ('00000000-0000-4000-8000-000000000202', '00000000-0000-4000-8000-000000000102',
     '00000000-0000-4000-8000-000000000002', 'Miguel Cruz', '2021-07-02', 'Kinder 2',
     'Active', '2026-06-02 09:30:00+08'),
    ('00000000-0000-4000-8000-000000000203', '00000000-0000-4000-8000-000000000103',
     '00000000-0000-4000-8000-000000000003', 'Alonzo Reyes', '2023-01-20', 'Preschool',
     'Active', '2026-06-03 14:00:00+08')
ON CONFLICT DO NOTHING;

-- ---------------------------------------------------------------------------
-- admissions.student_docs (block 10) — canonical DDL table (001).
-- ---------------------------------------------------------------------------
INSERT INTO admissions.student_docs
    (doc_id, student_id, doc_type, blob_path, verified_flag, uploaded_at)
VALUES
    ('00000000-0000-4000-8000-000000000901', '00000000-0000-4000-8000-000000000201',
     'Birth Certificate', 'admissions/seed/sofia_santos/birth_certificate.pdf', TRUE,
     '2026-06-01 10:05:00+08'),
    ('00000000-0000-4000-8000-000000000902', '00000000-0000-4000-8000-000000000201',
     'Report Card', 'admissions/seed/sofia_santos/q1_report_card.pdf', TRUE,
     '2026-06-01 10:06:00+08'),
    ('00000000-0000-4000-8000-000000000903', '00000000-0000-4000-8000-000000000202',
     'Birth Certificate', 'admissions/seed/miguel_cruz/birth_certificate.pdf', TRUE,
     '2026-06-02 09:35:00+08'),
    ('00000000-0000-4000-8000-000000000904', '00000000-0000-4000-8000-000000000203',
     'Good Moral Character', 'admissions/seed/alonzo_reyes/good_moral.pdf', FALSE,
     '2026-06-03 14:05:00+08')
ON CONFLICT DO NOTHING;

-- ---------------------------------------------------------------------------
-- billing.fee_schedules (block 04) — SY 2026-2027 (current) + SY 2025-2026.
-- The billing consumer auto-creates a ledger at enrollment ONLY when a fee
-- schedule exists for the child's level + school year, so these rows make the
-- Enrollment -> Ledger flow work for every level the frontend offers.
-- ---------------------------------------------------------------------------
INSERT INTO billing.fee_schedules
    (fee_id, school_year, level_name, tuition_amount, sibling_disc_pct)
VALUES
    ('00000000-0000-4000-8000-000000000301', '2026-2027', 'Nursery',   10000.00, 0),
    ('00000000-0000-4000-8000-000000000302', '2026-2027', 'Preschool', 10000.00, 10),
    ('00000000-0000-4000-8000-000000000303', '2026-2027', 'Kinder 1',  12000.00, 10),
    ('00000000-0000-4000-8000-000000000304', '2026-2027', 'Kinder 2',  12000.00, 10),
    ('00000000-0000-4000-8000-000000000305', '2026-2027', 'Kinder 3',  12000.00, 10),
    ('00000000-0000-4000-8000-000000000307', '2025-2026', 'Preschool',  9500.00, 10),
    ('00000000-0000-4000-8000-000000000308', '2025-2026', 'Kinder 1',  11500.00, 10),
    ('00000000-0000-4000-8000-000000000309', '2025-2026', 'Kinder 2',  11500.00, 10)
ON CONFLICT DO NOTHING;

-- ---------------------------------------------------------------------------
-- billing.student_ledgers (block 05) — one per enrolled student.
-- student_ref_id is a plain UUID (no FK) per the 002 DDL; it points at the
-- admissions.students rows above. fee_id is resolved via a subquery on
-- (school_year, level_name) so the seed is robust against pre-existing fee
-- schedule rows (ON CONFLICT DO NOTHING may keep an existing fee_id).
-- Balance invariant: balance = total_due - SUM(verified payments). All seeded
-- students are first children, so total_due = full tuition (no sibling disc).
--   LG1 Sofia  : due 12000.00, verified 5000+3000=8000   -> balance 4000.00 Partially Paid
--   LG2 Miguel : due 12000.00, verified 6000+6000=12000 -> balance    0.00 Paid
--   LG3 Alonzo : due 10000.00, verified 3000            -> balance 7000.00 Partially Paid
-- ---------------------------------------------------------------------------
INSERT INTO billing.student_ledgers
    (ledger_id, student_ref_id, fee_id, total_due, balance, ledger_status, created_at)
VALUES
    ('00000000-0000-4000-8000-000000000401', '00000000-0000-4000-8000-000000000201',
     (SELECT fee_id FROM billing.fee_schedules
       WHERE school_year = '2026-2027' AND level_name = 'Kinder 1'),
     12000.00, 4000.00, 'Partially Paid', '2026-06-01 10:10:00+08'),
    ('00000000-0000-4000-8000-000000000402', '00000000-0000-4000-8000-000000000202',
     (SELECT fee_id FROM billing.fee_schedules
       WHERE school_year = '2026-2027' AND level_name = 'Kinder 2'),
     12000.00, 0.00, 'Paid', '2026-06-02 09:40:00+08'),
    ('00000000-0000-4000-8000-000000000403', '00000000-0000-4000-8000-000000000203',
     (SELECT fee_id FROM billing.fee_schedules
       WHERE school_year = '2026-2027' AND level_name = 'Preschool'),
     10000.00, 7000.00, 'Partially Paid', '2026-06-03 14:10:00+08')
ON CONFLICT DO NOTHING;

-- ---------------------------------------------------------------------------
-- billing.payments (block 06) — mixed statuses so the Verify Payments screen
-- has Pending / Verified / Rejected rows. Recent dates are relative so the
-- Cash Flow default window (1st of month -> today) always shows collections.
--   P1,P2 verified (LG1)   P3 pending (LG1)
--   P4,P5 verified (LG2)   P6 verified (LG3)   P7 rejected (LG3)
-- ---------------------------------------------------------------------------
INSERT INTO billing.payments
    (payment_id, ledger_id, amount_paid, payment_channel, reference_no,
     proof_blob_url, verification_sts, verified_by, paid_at, receipt_blob_path)
VALUES
    ('00000000-0000-4000-8000-000000000501', '00000000-0000-4000-8000-000000000401',
     5000.00, 'GCash', 'GC-2026-0001', 'billing/seed/p1_proof.png', 'Verified', 'dev-user',
     CURRENT_DATE - 4, 'billing/seed/p1_receipt.pdf'),
    ('00000000-0000-4000-8000-000000000502', '00000000-0000-4000-8000-000000000401',
     3000.00, 'Maya', 'MY-2026-0002', 'billing/seed/p2_proof.png', 'Verified', 'dev-user',
     CURRENT_DATE - 2, 'billing/seed/p2_receipt.pdf'),
    ('00000000-0000-4000-8000-000000000503', '00000000-0000-4000-8000-000000000401',
     2000.00, 'GCash', 'GC-2026-0003', 'billing/seed/p3_proof.png', 'Pending', NULL,
     CURRENT_DATE - 1, NULL),
    ('00000000-0000-4000-8000-000000000504', '00000000-0000-4000-8000-000000000402',
     6000.00, 'Bank Transfer', 'BT-2026-0004', 'billing/seed/p4_proof.png', 'Verified', 'dev-user',
     date_trunc('month', CURRENT_DATE) - INTERVAL '1 month' + INTERVAL '14 days',
     'billing/seed/p4_receipt.pdf'),
    ('00000000-0000-4000-8000-000000000505', '00000000-0000-4000-8000-000000000402',
     6000.00, 'Bank Transfer', 'BT-2026-0005', 'billing/seed/p5_proof.png', 'Verified', 'dev-user',
     date_trunc('month', CURRENT_DATE) - INTERVAL '1 month' + INTERVAL '27 days',
     'billing/seed/p5_receipt.pdf'),
    ('00000000-0000-4000-8000-000000000506', '00000000-0000-4000-8000-000000000403',
     3000.00, 'Cash', 'CASH-2026-0006', NULL, 'Verified', 'dev-user',
     CURRENT_DATE - 6, 'billing/seed/p6_receipt.pdf'),
    ('00000000-0000-4000-8000-000000000507', '00000000-0000-4000-8000-000000000403',
     1500.00, 'Maya', 'MY-2026-0007', 'billing/seed/p7_proof.png', 'Rejected', 'dev-user',
     CURRENT_DATE - 3, NULL)
ON CONFLICT DO NOTHING;

-- ---------------------------------------------------------------------------
-- billing.expenses (block 07) — recent (this month) + last month so the
-- Cash Flow screen has data for the default window and for a last-month view.
-- ---------------------------------------------------------------------------
INSERT INTO billing.expenses
    (expense_id, category, description, amount, expense_date, recorded_by, created_at)
VALUES
    ('00000000-0000-4000-8000-000000000601', 'Utilities',
     'Electricity and water bill - school building', 1850.00,
     CURRENT_DATE - 2, 'admin_finance', CURRENT_DATE - 2),
    ('00000000-0000-4000-8000-000000000602', 'Supplies',
     'Art and learning materials for Kinder', 950.50,
     CURRENT_DATE - 5, 'admin_finance', CURRENT_DATE - 5),
    ('00000000-0000-4000-8000-000000000603', 'Salaries',
     'Monthly salaries - teaching staff', 25000.00,
     date_trunc('month', CURRENT_DATE) - INTERVAL '1 month' + INTERVAL '14 days',
     'principal', date_trunc('month', CURRENT_DATE) - INTERVAL '1 month' + INTERVAL '14 days'),
    ('00000000-0000-4000-8000-000000000604', 'Maintenance',
     'Repairs - classroom floor and comfort rooms', 1200.00,
     date_trunc('month', CURRENT_DATE) - INTERVAL '1 month' + INTERVAL '20 days',
     'admin_finance', date_trunc('month', CURRENT_DATE) - INTERVAL '1 month' + INTERVAL '20 days'),
    ('00000000-0000-4000-8000-000000000605', 'Transportation',
     'Field trip van rental - Kinder 3', 3500.00,
     CURRENT_DATE - 1, 'admin_finance', CURRENT_DATE - 1)
ON CONFLICT DO NOTHING;

-- ---------------------------------------------------------------------------
-- engagement.announcements (block 08) — staff see all rows; an Enrolled Parent
-- sees target_audience = 'All Parents' OR = their student_level claim.
-- ---------------------------------------------------------------------------
INSERT INTO engagement.announcements
    (announcement_id, title, body, target_audience, posted_by_role, published_at)
VALUES
    ('00000000-0000-4000-8000-000000000701', 'Enrollment period reminder',
     'Enrollment for SY 2026-2027 is ongoing. Please submit the requirements at the school front desk or through your child''s class adviser.',
     'All Parents', 'principal', CURRENT_DATE - 10),
    ('00000000-0000-4000-8000-000000000702', 'Kinder 1 orientation',
     'Dear Kinder 1 parents, our orientation will be on the first Saturday of the month at 9:00 AM in the school gym. Kindly confirm your attendance.',
     'Kinder 1', 'principal', CURRENT_DATE - 6),
    ('00000000-0000-4000-8000-000000000703', 'Kinder 2 library schedule',
     'The Kinder 2 library reading hour is every Wednesday, 10:00 AM to 11:00 AM.',
     'Kinder 2', 'teacher', CURRENT_DATE - 4),
    ('00000000-0000-4000-8000-000000000704', 'Kinder 3 open house',
     'Prospective parents are invited to the Kinder 3 open house and classroom demonstration.',
     'Kinder 3', 'admin_finance', CURRENT_DATE - 2),
    ('00000000-0000-4000-8000-000000000705', 'Classes suspended on Friday',
     'Classes will be suspended this Friday due to the city holiday. Online activities will resume on Monday.',
     'All Parents', 'principal', CURRENT_DATE - 1)
ON CONFLICT DO NOTHING;

-- ---------------------------------------------------------------------------
-- engagement.parent_feedback (block 09) — guardian_ref_id is a plain UUID
-- (no FK) per the 003 DDL; it references the guardians above so staff can
-- reply and parents can see their own history.
-- ---------------------------------------------------------------------------
INSERT INTO engagement.parent_feedback
    (feedback_id, guardian_ref_id, category, message, status, admin_reply, submitted_at)
VALUES
    ('00000000-0000-4000-8000-000000000801', '00000000-0000-4000-8000-000000000001',
     'Billing',
     'Will the installment for Sofia be due before the semester break? Would like to confirm the due date.',
     'Open', NULL, CURRENT_DATE - 3),
    ('00000000-0000-4000-8000-000000000802', '00000000-0000-4000-8000-000000000002',
     'Inquiry',
     'What are the requirements for the Kinder 2 portfolio?',
     'Answered',
     'Please prepare the portfolio with samples of the child''s work, the PSA birth certificate, and the first quarter report card.',
     CURRENT_DATE - 6),
    ('00000000-0000-4000-8000-000000000803', '00000000-0000-4000-8000-000000000003',
     'Schedule',
     'Would it be possible to adjust the pickup time for Alonzo until 5:30 PM this month?',
     'Answered',
     'Yes, late pickup until 5:30 PM is allowed until the end of the month. Please coordinate with the front desk.',
     CURRENT_DATE - 8),
    ('00000000-0000-4000-8000-000000000804', '00000000-0000-4000-8000-000000000001',
     'Transportation',
     'Is the van service available for the Kinder 1 route?',
     'Closed',
     'The van service covers the Kinder 1 route starting next semester. We will announce the schedule here.',
     CURRENT_DATE - 15),
    ('00000000-0000-4000-8000-000000000805', '00000000-0000-4000-8000-000000000002',
     'Billing',
     'I would like a copy of the official receipt for the second installment.',
     'Open', NULL, CURRENT_DATE - 1)
ON CONFLICT DO NOTHING;

-- ---------------------------------------------------------------------------
-- admissions.documents (block 11) — upload shim.
-- KNOWN SCHEMA GAP: the admissions-svc ORM (models.Document) and the
-- POST /v1/admissions/leads/documents upload endpoint target
-- admissions.documents, but the canonical DDL (001) only defines
-- admissions.student_docs. tests/qa/test_qa03_sas.py creates this same shim
-- with CREATE TABLE IF NOT EXISTS. We mirror that shape here so the Enrollment
-- document-upload flow works out of the box. NOTE: QA-03 drops this table in
-- its teardown — re-run apply_seed.ps1 afterwards to restore the seed rows.
-- child_id is a plain UUID (no FK) so the ORM insert path never hits a
-- missing admissions.children table.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS admissions.documents (
    document_id   UUID PRIMARY KEY,
    guardian_id   UUID NOT NULL REFERENCES admissions.guardians (guardian_id) ON DELETE CASCADE,
    child_id      UUID,
    doc_type      TEXT NOT NULL,
    doc_name      TEXT NOT NULL,
    file_path     TEXT NOT NULL,
    file_size     INTEGER NOT NULL,
    mime_type     TEXT NOT NULL,
    academic_year TEXT,
    semester      TEXT,
    is_current    BOOLEAN NOT NULL DEFAULT TRUE,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

INSERT INTO admissions.documents
    (document_id, guardian_id, child_id, doc_type, doc_name, file_path,
     file_size, mime_type, academic_year, semester, is_current, created_at)
VALUES
    ('00000000-0000-4000-8000-000000001001', '00000000-0000-4000-8000-000000000001',
     NULL, 'Birth Certificate', 'sofia_santos_birth_cert.pdf',
     'blob://admissions-seed/guardians/g1/birth_cert.pdf', 245760, 'application/pdf',
     '2026-2027', NULL, TRUE, '2026-06-01 10:05:00+08'),
    ('00000000-0000-4000-8000-000000001002', '00000000-0000-4000-8000-000000000001',
     NULL, 'Report Card', 'sofia_santos_q1_report_card.pdf',
     'blob://admissions-seed/guardians/g1/q1_report_card.pdf', 180224, 'application/pdf',
     '2026-2027', NULL, TRUE, '2026-06-01 10:06:00+08'),
    ('00000000-0000-4000-8000-000000001003', '00000000-0000-4000-8000-000000000002',
     NULL, 'Birth Certificate', 'miguel_cruz_birth_cert.pdf',
     'blob://admissions-seed/guardians/g2/birth_cert.pdf', 231424, 'application/pdf',
     '2026-2027', NULL, TRUE, '2026-06-02 09:35:00+08')
ON CONFLICT DO NOTHING;

COMMIT;

-- =============================================================================
-- End of seed. Re-running this file is a no-op (deterministic UUIDs +
-- ON CONFLICT DO NOTHING). To reset demo data completely, TRUNCATE the tables
-- (with CASCADE for admissions.documents) and re-run apply_seed.ps1.
-- =============================================================================