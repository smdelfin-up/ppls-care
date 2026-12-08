# JWT Claim Contract (Entra External ID)

The services read identity/scoping data from claims in the Entra External ID
access token (validated by `ppls_core.dependencies.get_current_user`). Claims
are never taken from request bodies, so clients cannot spoof them.

| Claim | Type | Used by | Behavior when missing |
|---|---|---|---|
| `roles` | string[] | every authenticated route (`ppls_core.rbac.require_role`) | 401 (no token) / 403 (role denial) |
| `guardian_ref_id` | UUID string | `POST /v1/engagement/feedback` (parent identity) | 401 `token missing guardian_ref_id claim` |
| `student_level` | string | `GET /v1/engagement/announcements` (parent scoping) | 401 `token missing student_level claim` |
| `oid` | string | owner checks (e.g. ledger read — the student's guardian) | 403/404 per route |

## `student_level` (announcement scoping)

`GET /v1/engagement/announcements` scopes an Enrolled Parent's view to:

- rows with `target_audience = 'All Parents'`, plus
- rows whose `target_audience` **exactly equals** the `student_level` claim.

The claim value must match the announcement `target_audience` string used at
publish time (e.g. `Kinder 1`). Staff roles (principal, admin_finance,
teacher) bypass scoping and see every row.

> Note: the QA-07 test broadcasts to `Kinder 1 Parents` while the frontend
> composer offers `Kinder 1`; exact-match scoping means the claim must equal
> the stored audience string. Align the audience vocabulary when seeding
> production data.