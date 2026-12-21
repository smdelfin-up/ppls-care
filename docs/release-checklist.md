# PPLS-CARE Release Checklist

This document defines the **exit criteria** that must all be satisfied before
the PPLS-CARE system is cleared for production release.

Run the automated gate check:

```sh
python tests/release_gate.py --dry-run   # print this checklist
python tests/release_gate.py             # evaluate all gates
```

The script exits **0** if all gates pass (or are skipped), **1** if any gate
fails.

---

## Gate 1 — QA Acceptance Tests (QA-01 … QA-10)

| Criterion | Detail |
|-----------|--------|
| **What** | All 10 manuscript QA acceptance tests pass |
| **Source** | `pytest --junitxml=tests/qa-results.xml tests/qa/` |
| **Pass** | 0 failures, 0 errors |
| **Artefact** | `PPLS_QA_RESULTS` (default: `tests/qa-results.xml`) |

Covers: inquiry intake, enrollment, SAS URLs, ledger, payment verification,
receipt photo upload, notifications, RBAC, rate limiting, and the full E2E flow.

---

## Gate 2 — OWASP ZAP Baseline Scan

| Criterion | Detail |
|-----------|--------|
| **What** | Zero High or Critical findings across all 3 services |
| **Source** | `zaproxy/action-baseline-v2` (`.github/workflows/security.yml`) |
| **Pass** | 0 High, 0 Critical |
| **Artefact** | `PPLS_ZAP_REPORT` (default: `tests/zap-report.json`) |

Configuration: `tests/security/zap_baseline.conf` (Default Policy active scan,
Bearer JWT auth, `/healthz` excluded).

---

## Gate 3 — Defect Thresholds

| Severity | Max Open | Notes |
|----------|----------|-------|
| S1 (Critical) | **0** | Blocks release |
| S2 (High) | **0** | Blocks release |
| S3 (Medium) | **≤ 2** | Must have mitigation plan |
| S4 (Low) | Deferred | Tracked post-release |

| Criterion | Detail |
|-----------|--------|
| **Source** | Defect tracker export |
| **Artefact** | `PPLS_DEFECTS` (default: `tests/defects.json`) |

Expected JSON format:
```json
{"S1": 0, "S2": 0, "S3": 1, "S4": 3}
```

---

## Gate 4 — Performance Thresholds

| Metric | Threshold | Source |
|--------|-----------|--------|
| Cold Container Apps wake | **< 4 s** | Locust `@events.quitting` listener |
| Warm p95 latency | **< 2 s** | Locust stats |
| HTTP 5xx errors | **0** | Locust response log |

| Criterion | Detail |
|-----------|--------|
| **Source** | `tests/perf/locustfile.py` |
| **Artefact** | `PPLS_PERF_RESULTS` (default: `tests/perf-results.json`) |

Expected JSON format:
```json
{"cold_wake_s": 2.5, "p95_s": 1.2, "http_5xx_count": 0}
```

---

## Gate 5 — SUS Usability

| Criterion | Detail |
|-----------|--------|
| **What** | Mean SUS ≥ 75.0 across all 5 personas |
| **Source** | `tests/usability/sus_survey.md` runbook |
| **Pass** | Mean score ≥ 75.0 ("Good" or better) |
| **Artefact** | `PPLS_SUS_RESULTS` (default: `tests/sus-results.json`) |

Personas: Principal, Admin/Finance, Teacher, Enrolled Parent, Prospective
Parent.

Expected JSON format:
```json
{"mean_score": 82.5, "personas": {"principal": 95.0, "admin_finance": 77.5, "teacher": 80.0, "enrolled_parent": 87.5, "prospective_parent": 75.0}}
```

---

## Sign-off

| Role | Name | Date | Signature |
|------|------|------|-----------|
| QA Lead | | | |
| Security Lead | | | |
| Product Owner | | | |

> All five gates must show **PASS** (or **SKIPPED** with documented
> justification) before the release is signed off.
