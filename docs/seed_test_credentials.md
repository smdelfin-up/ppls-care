# PPLS-CARE — Seed Test Credentials & Per-Role Cheat Sheet

> Companion to `infra/db/006_seed.sql` + `infra/db/apply_seed.ps1`.
> How to authenticate as each role and see the seeded demo data on every screen.

**TL;DR**

```powershell
# 1) Apply the seed (idempotent — safe to re-run)
powershell -ExecutionPolicy Bypass -File infra\db\apply_seed.ps1

# 2) Start the frontend
cd frontend; npm run dev

# 3) Open the app and sign in on the credential screen (ID + password).
#    Every account uses the password:  PPLS2026
#      principal · finance · teacher · parent · parent2 · parent3 · applicant
#    (see the table in §0 below)
```

> The in-app sign-in screen (`/app`) now validates these tester credentials and
> mints a JWT carrying the account's **full claim set** — including the parent
> `guardian_ref_id` / `student_level` claims — so Feedback and Announcements work
> immediately after login. The token-minter script (§3) and `localStorage`
> injection (§6) remain available for curl/Postman and kiosk-style setups.

---

## 0. Tester sign-in credentials (the `/app` login screen)

The `/app` screen is a credential login. Enter an **ID** + **password** below — every
account shares the password **`PPLS2026`**. The screen also has a collapsible
**"Demo credentials"** panel listing these IDs in-app.

| ID | Password | Role | Who it is / what it unlocks |
|---|---|---|---|
| `principal` | `PPLS2026` | `principal` | Everything: leads, ledgers, payments, verify, expenses, cash flow, announcements, feedback queue |
| `finance` | `PPLS2026` | `admin_finance` | Same staff access as principal (billing/finance views) |
| `teacher` | `PPLS2026` | `teacher` | Can create announcements only |
| `parent` | `PPLS2026` | `enrolled_parent` | Maria Santos (G1) → Sofia's ledger; Feedback + scoped Announcements work (claims included) |
| `parent2` | `PPLS2026` | `enrolled_parent` | Ramon Cruz (G2) → Miguel's ledger |
| `parent3` | `PPLS2026` | `enrolled_parent` | Liza Reyes (G3) → Alonzo's ledger |
| `applicant` | `PPLS2026` | `prospective_parent` | Least privileged — public inquiry only |

> Source of truth: `frontend/src/auth/testAccounts.ts`. The parent `oid`s match the
> seeded guardians' `entra_user_id` so each parent's **ledger owner check passes**
> (§4). The header role switcher still lets you preview other roles, and now preserves
> the parent claims when you do.

---

## 1. How dev auth works (and why some screens need extra claims)

There is **no Entra tenant** in this environment. The services decode the bearer
JWT with `verify_signature: False` and check only two things
(`shared/ppls_core/dependencies.py`):

| Check | Value |
|---|---|
| `aud` | must equal `JWT_AUDIENCE` = **`ppls-care`** |
| `exp` | must be in the future |
| signature | **ignored** — but the segment must be well-formed base64url of the HS256 digest size (43 chars = 32 bytes); PyJWT >= 2.15 rejects malformed segments (e.g. the old `devsig`) with "Invalid crypto padding" even under `verify_signature: False` |

So any token with the right `aud`, a future `exp`, and a `roles` array is accepted.

**The frontend's credential sign-in** (`frontend/src/App.tsx` → `Login`, backed by
`frontend/src/auth/testAccounts.ts`) validates a tester ID/password and mints a token
carrying the account's **full claim set** (`oid`, `roles`, `name`, `aud`, `exp`, plus
`guardian_ref_id` / `student_level` for parent accounts). That is enough for:

- every **role-gated screen** (the RBAC gate reads `roles`),
- the parent **Ledger** + **payment-proof** screens (the owner check matches the
  ledger's guardian `entra_user_id` against the token's `oid`), and
- the two parent screens that need additional claims:

| Screen | Extra claim required | Why |
|---|---|---|
| **Feedback** (`POST /v1/engagement/feedback`) | `guardian_ref_id` | identifies which guardian is submitting |
| **Announcements** (parent view) | `student_level` | scopes the audience to the child's level |

The header **role switcher** re-mints the token with a new `roles` entry while
**preserving** `oid` + the parent claims, so switching roles never drops the claims
Feedback / Announcements need. For curl/Postman or kiosk setups, use
**`infra/db/mint_dev_token.ps1`** (below) or set `VITE_DEV_AUTH_TOKEN`.

---

## 2. Token claims reference

| Claim | Required | Notes |
|---|---|---|
| `oid` | yes | user id. Default **`dev-user`** = seeded guardian **G1** (Maria Santos), so the default parent token owns Sofia's ledger. |
| `roles` | yes | array; one or more of `principal`, `admin_finance`, `teacher`, `enrolled_parent`, `prospective_parent`. |
| `name` | no | display name. |
| `aud` | yes | must be `ppls-care`. |
| `exp` | yes | future unix timestamp (minter defaults to +8h). |
| `guardian_ref_id` | parent Feedback | UUID of the guardian (G1 = `00000000-0000-4000-8000-000000000001`). |
| `student_level` | parent Announcements | must **exactly** equal an announcement `target_audience` (e.g. `Kinder 1`). |

---

## 3. The minter — `infra/db/mint_dev_token.ps1`

```powershell
# Full staff tokens
.\mint_dev_token.ps1 -Role principal
.\mint_dev_token.ps1 -Role admin_finance
.\mint_dev_token.ps1 -Role teacher

# Parent tokens (add claims for Feedback + Announcements)
.\mint_dev_token.ps1 -Role enrolled_parent `
    -GuardianRefId 00000000-0000-4000-8000-000000000001 -StudentLevel 'Kinder 1'   # G1 / Sofia

# A different guardian (G2 / Miguel) — oid must match that guardian's entra_user_id
.\mint_dev_token.ps1 -Role enrolled_parent -Oid 'entra-ramon-cruz-002' `
    -GuardianRefId 00000000-0000-4000-8000-000000000002 -StudentLevel 'Kinder 2' -Hours 24
```

The script prints a single-line JWT (`header.payload.<43-char placeholder>`). Copy it and
inject it (§6). It is **not** signature-verified, but the placeholder segment must stay
well-formed base64url (32 bytes) — PyJWT >= 2.15 rejects malformed segments with a 401.

---

## 4. Per-role matrix

Source of truth: `tests/qa/test_rbac_matrix.py` (5 roles × 17 non-SAS endpoints).

| Role | What it unlocks | Seeded data it can see |
|---|---|---|
| **principal** | Everything: leads, ledgers, payments, verify, expenses, cash flow, invoice job, announcements create, feedback list/reply | All 9 leads, all 3 ledgers, all 7 payments, all 5 expenses, all announcements, all feedback |
| **admin_finance** | Identical to principal across all 17 endpoints | Same as principal |
| **teacher** | `POST /v1/engagement/announcements` only | Can create announcements; no leads/billing/feedback-list access |
| **enrolled_parent** | Own-child ledger (oid owner check), payment proof, feedback submit; scoped announcements (needs `student_level`) | Only their own child's ledger + payments |
| **prospective_parent** | Public inquiry only (`POST /v1/admissions/inquiries`) | Least privileged — no staff/parent screens |

> **Note:** `principal` and `admin_finance` have identical access across all 17
> non-SAS endpoints; the differences between them live in the SAS routes, not here.

### Per-guardian parent tokens

| Guardian | `oid` | `guardian_ref_id` | `student_level` | Child (ledger) |
|---|---|---|---|---|
| **G1 Maria Santos** *(default dev parent)* | `dev-user` | `00000000-0000-4000-8000-000000000001` | `Kinder 1` | Sofia Santos — LG1 `...000000000401` |
| **G2 Ramon Cruz** | `entra-ramon-cruz-002` | `00000000-0000-4000-8000-000000000002` | `Kinder 2` | Miguel Cruz — LG2 `...000000000402` |
| **G3 Liza Reyes** | `entra-liza-reyes-003` | `00000000-0000-4000-8000-000000000003` | `Preschool` | Alonzo Reyes — LG3 `...000000000403` |

> The parent **ledger** owner check compares the token's `oid` against the ledger's
> guardian `entra_user_id`. G1 is the only guardian whose `entra_user_id` is `dev-user`,
> so **only G1's ledger works with the default `oid`**. To view Miguel's or Alonzo's
> ledger, mint with the matching `oid` from the table above.

---

## 5. Seeded demo data reference

All UUIDs are deterministic: `00000000-0000-4000-8000-0000000000NN` (shown short as `...NN`).

### Guardians (`admissions.guardians`)
| ID | `entra_user_id` | Name | Child |
|---|---|---|---|
| `...000000000001` | `dev-user` | Maria Santos (Mother) | Sofia Santos |
| `...000000000002` | `entra-ramon-cruz-002` | Ramon Cruz (Father) | Miguel Cruz |
| `...000000000003` | `entra-liza-reyes-003` | Liza Reyes (Guardian) | Alonzo Reyes |

### Students (`admissions.students`)
| ID | Name | Level | Guardian |
|---|---|---|---|
| `...000000000201` | Sofia Santos | Kinder 1 | G1 |
| `...000000000202` | Miguel Cruz | Kinder 2 | G2 |
| `...000000000203` | Alonzo Reyes | Preschool | G3 |

### Leads (`admissions.inquiry_leads`) — 9 rows, one per pipeline stage
| ID | Child | Level | Status | Source |
|---|---|---|---|---|
| `...000000000101` | Sofia Santos | Kinder 1 | Enrolled | Referral |
| `...000000000102` | Miguel Cruz | Kinder 2 | Enrolled | Walk-in |
| `...000000000103` | Alonzo Reyes | Preschool | Enrolled | Facebook |
| `...000000000104` | Bea Mendoza | Kinder 1 | New Inquiry | Website |
| `...000000000105` | Dana Villanueva | Kinder 3 | School Tour | Referral |
| `...000000000106` | Erik Bautista | Preschool | Pending Docs | Walk-in |
| `...000000000107` | Fiona Garcia | Kinder 2 | Withdrawn | Website |
| `...000000000108` | *(NULL)* | Kinder 1 | New Inquiry | Website |
| `...000000000109` | Hannah Lee | Kinder 3 | School Tour | Facebook |

> `...000000000108` has `child_name`/`child_dob`/`email` as **NULL** (legitimate
> partial public-intake). Its LeadPipeline card shows a blank title with the contact
> fallback — expected, not a bug.

### Fee schedules (`billing.fee_schedules`) — SY 2026-2027 (current)
Nursery ₱10,000 · Preschool ₱10,000 · Kinder 1 ₱12,000 · Kinder 2 ₱12,000 ·
Kinder 3 ₱12,000 (sibling discount 10%; Nursery 0%).
SY 2025-2026 rows (Preschool/Kinder 1/Kinder 2) are also present for historical views.

### Ledgers (`billing.student_ledgers`)
| ID | Student | Due | Verified | Balance | Status |
|---|---|---|---|---|---|
| `...000000000401` | Sofia | 12,000 | 8,000 | **4,000** | Partially Paid |
| `...000000000402` | Miguel | 12,000 | 12,000 | **0** | Paid |
| `...000000000403` | Alonzo | 10,000 | 3,000 | **7,000** | Partially Paid |

Invariant: `balance = total_due − SUM(payments WHERE verification_sts='Verified')`.

### Payments (`billing.payments`) — 7 rows, mixed statuses for the Verify queue
| ID | Ledger | Amount | Channel | Status |
|---|---|---|---|---|
| `...000000000501` | LG1 Sofia | 5,000 | GCash | Verified |
| `...000000000502` | LG1 Sofia | 3,000 | Maya | Verified |
| `...000000000503` | LG1 Sofia | 2,000 | GCash | **Pending** |
| `...000000000504` | LG2 Miguel | 6,000 | Bank Transfer | Verified |
| `...000000000505` | LG2 Miguel | 6,000 | Bank Transfer | Verified |
| `...000000000506` | LG3 Alonzo | 3,000 | Cash | Verified |
| `...000000000507` | LG3 Alonzo | 1,500 | Maya | **Rejected** |

The Verify Payments queue shows `...000000000503` (Pending). Recent dates are relative
(`CURRENT_DATE - N`) so the Cash Flow default window (1st → today) stays populated.

### Expenses (`billing.expenses`) — 5 rows
Utilities ₱1,850 · Supplies ₱950.50 · Salaries ₱25,000 (last month) ·
Maintenance ₱1,200 (last month) · Transportation ₱3,500.

### Announcements (`engagement.announcements`) — 5 rows
Audiences: `All Parents`, `Kinder 1`, `Kinder 2`, `Kinder 3`. Staff see all rows;
an enrolled parent sees `All Parents` OR their own `student_level`.

### Feedback (`engagement.parent_feedback`) — 5 rows
Submitted by the seeded guardians; visible to principal/admin_finance in the reply queue.

---

## 6. Injecting tokens into the frontend

The frontend reads the bearer token from `localStorage` under the key
**`ppls.auth.token`** (`TOKEN_STORAGE_KEY` in `frontend/src/auth/AuthContext.tsx`).

**A. Browser console (easiest — no rebuild):**
```js
localStorage.setItem('ppls.auth.token', '<paste-token>');
location.reload();
```

**B. Env var (baked at build time):** set `VITE_DEV_AUTH_TOKEN=<token>` in
`frontend/.env.local` and restart `npm run dev`. Handy for kiosk-style testers who
won't open DevTools.

**C. curl / Postman (direct service or gateway call):**
```
Authorization: Bearer <token>
```

> **Role-switcher note:** the header role switcher re-mints the token with a new
> `roles` entry but **preserves** `oid` + the parent `guardian_ref_id` /
> `student_level` claims, so switching roles no longer drops the claims that
> Feedback / Announcements need. (Earlier builds dropped them; if you're on an older
> build, re-inject a `mint_dev_token.ps1` token after switching.)

---

## 7. Per-screen walkthrough

| Screen | Sign in as | What you should see |
|---|---|---|
| **LeadPipeline** | `principal` / `admin_finance` | 9 lead cards across all stages; `...000000000108` shows a blank title (NULL child_name) + contact fallback |
| **Enrollment** | `principal` / `admin_finance` | Enrolled leads L1–L3 prefill; a fee schedule exists for every level, so the Enrollment → Ledger flow works |
| **Ledger (parent)** | `enrolled_parent` (oid `dev-user`) | Sofia's LG1: due 12,000 / balance 4,000 / Partially Paid; payment-proof upload works |
| **Ledger (finance)** | `admin_finance` | All 3 ledgers |
| **Verify Payments** | `admin_finance` / `principal` | `...000000000503` (Pending, ₱2,000) in the queue; Verify/Reject updates the balance |
| **Cash Flow** | `admin_finance` / `principal` | Collections (verified payments) + the 5 expenses inside the default window (1st → today) |
| **Announcements (staff)** | `principal` / `admin_finance` / `teacher` | All 5 announcements; composer audiences match the seeded vocabulary |
| **Announcements (parent)** | `enrolled_parent` + `student_level` | Only `All Parents` + their own level (e.g. Kinder 1) |
| **Feedback (parent)** | `enrolled_parent` + `guardian_ref_id` | Submit form works (needs the `guardian_ref_id` claim) |
| **Feedback (staff)** | `admin_finance` / `principal` | The 5 seeded feedback rows in the reply queue |

---

## 8. Caveats & known quirks

1. **Dirty dev volumes.** Reused Postgres volumes carry leftover data from earlier test
   sessions (e.g. ~95 leads, 22 ledgers, and a junk `99999.00` "Verified" payment that
   makes 2 ledgers report `expected_balance = -91799.00` in the consistency check). The
   seed is deliberately **non-destructive** (`ON CONFLICT DO NOTHING` everywhere,
   subquery FK resolution), so it coexists with leftovers instead of wiping them. Use §9
   for a pristine state.

2. **Announcement audience vocabulary.** The seed uses `All Parents`, `Kinder 1`,
   `Kinder 2`, `Kinder 3` — matching the frontend composer's exact-match scoping (see the
   scoping note in `docs/claims.md`). QA-07's `Kinder 1 Parents` is a separate flagged
   test artifact and is **not** part of the seed vocabulary.

3. **QA-03 teardown drops `admissions.documents`.** The canonical DDL (001) only defines
   `student_docs`; the seed creates an `admissions.documents` shim (the ORM + upload
   endpoint target it). `test_qa03_sas.py` **drops** that shim in teardown — re-run
   `apply_seed.ps1` after QA-03 to restore it.

4. **NULL child_name leads are realistic.** Two public-intake rows (`...000000000108`,
   `...000000000109`) have NULL `child_name`/`child_dob`/`email`. The frontend renders a
   blank title with a contact fallback (`?? 'No contact on file'`) — no crash.

5. **`prospective_parent` has the least access.** It can only submit the public inquiry;
   it has no staff/parent screens.

6. **PyJWT is required for the QA tests.** The local `.venv` may not have `PyJWT`
   (`import jwt` fails). Run `pip install PyJWT` before executing the `tests/qa` suites.

---

## 9. Reset to a pristine state (optional)

To wipe leftovers and keep **only** the seeded demo data:

```powershell
# Truncate all app tables (CASCADE handles FKs), then re-seed
@"
TRUNCATE TABLE
  admissions.guardians, admissions.inquiry_leads, admissions.students,
  admissions.student_docs, admissions.documents,
  billing.fee_schedules, billing.student_ledgers, billing.payments, billing.expenses,
  engagement.announcements, engagement.processed_events, engagement.parent_feedback
CASCADE;
"@ | docker exec -i ppls-postgres psql -U ppls -d ppls_care -v ON_ERROR_STOP=1

powershell -ExecutionPolicy Bypass -File infra\db\apply_seed.ps1 -SeedOnly
```

> **Warning:** destructive — removes **all** data, including anything created through the
> UI. Use only when you need a clean demo state.