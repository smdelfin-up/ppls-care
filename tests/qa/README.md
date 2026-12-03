# QA tests (Phase 9)

Focused acceptance tests, one file per manuscript QA item (QA-01 … QA-10),
named `test_qaNN_<area>.py`. Each file maps 1:1 to a Phase 9 prompt (P-9.1 …
P-9.10) and to the matching exit criterion in the manuscript.

**Live-service tests.** Like `tests/contract`, the QA tests run against the
real services on their local dev ports (admissions :8000, billing :8001,
engagement :8002). A test file skips when its service is unreachable, unless
`PPLS_QA_REQUIRE_LIVE=1` (set by the `qa.yml` workflow), in which case a
missing service fails the run.

**CI.** `.github/workflows/qa.yml` seeds the schema DDL into a Postgres 16
service, starts the required service(s), and runs `pytest tests/qa`.

| File | QA item | Service |
| --- | --- | --- |
| `test_qa01_inquiry.py` | QA-01 Inquiry intake (201 / 422 / 429) | admissions |
