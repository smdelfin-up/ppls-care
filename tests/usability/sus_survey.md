# P-9.14 — System Usability Scale (SUS) Survey

## Purpose

Assess the perceived usability of the PPLS-CARE system from the perspective
of each of the 5 target personas. The SUS is a validated, 10-item instrument
that produces a 0–100 score. A **release gate** of **mean SUS ≥ 75.0** across
all 5 personas is required before production sign-off.

---

## The 10 SUS Items

Respondents rate each statement on a 5-point Likert scale:

| # | Statement | 1 | 2 | 3 | 4 | 5 |
|---|-----------|---|---|---|---|---|
| 1 | I think that this system is easy to use. | ○ | ○ | ○ | ○ | ○ |
| 2 | I found this system unnecessarily complex. | ○ | ○ | ○ | ○ | ○ |
| 3 | I thought this system was easy to learn. | ○ | ○ | ○ | ○ | ○ |
| 4 | I think that I needed the help of a technical person to use this system. | ○ | ○ | ○ | ○ | ○ |
| 5 | I found that the functions in this system were well integrated. | ○ | ○ | ○ | ○ | ○ |
| 6 | I found this system very inconsistent. | ○ | ○ | ○ | ○ | ○ |
| 7 | I would imagine that most people would learn to use this system quickly. | ○ | ○ | ○ | ○ | ○ |
| 8 | I found this system very difficult to use. | ○ | ○ | ○ | ○ | ○ |
| 9 | I felt confident using this system. | ○ | ○ | ○ | ○ | ○ |
| 10 | I needed to learn a lot of things before I could get going with this system. | ○ | ○ | ○ | ○ | ○ |

**Scale anchors:**
1 = Strongly Disagree · 2 = Disagree · 3 = Neutral · 4 = Agree · 5 = Strongly Agree

> Items 2, 4, 6, 8, 10 are **negatively worded** (reverse-scored).

---

## Scoring

| Item | Formula (response = Likert value 1–5) |
|------|---------------------------------------|
| Odd (1, 3, 5, 7, 9) | `(response − 1) × 2.5` |
| Even (2, 4, 6, 8, 10) | `(5 − response) × 2.5` |

**Total SUS score** = sum of all 10 item scores → range **0–100**.

### Interpretation bands

| Score | Interpretation |
|-------|----------------|
| ≥ 80 | Excellent (world class) |
| ≥ 75 | Good |
| ≥ 68 | OK (marginal) |
| ≥ 50 | Below average |
| ≥ 30 | Poor |
| < 30 | Very poor (unacceptable) |

### Release gate

> **Mean SUS across all 5 personas ≥ 75.0** (i.e., "Good" or better).

---

## Personas

| # | Persona | Role (JWT) | Key journeys |
|---|---------|------------|--------------|
| 1 | Principal | `principal` | Lead pipeline, enrollment, announcements, feedback |
| 2 | Admin/Finance | `admin_finance` | Payment verification, cash flow, expense entry, invoices |
| 3 | Teacher | `teacher` | Lead pipeline (read), announcements |
| 4 | Enrolled Parent | `enrolled_parent` | Ledger view, proof-of-payment upload, feedback |
| 5 | Prospective Parent | `prospective_parent` | Public inquiry intake |

---

## Runbook — Administering the SUS

### Prerequisites

- The PPLS-CARE system is deployed (or running locally via `make up-local`).
- All 5 personas can authenticate (Entra External ID dev tokens or the
  frontend dev role switcher).
- A quiet 15-minute session per persona (no interruptions).
- A copy of this document (or a printed form) for each respondent.

### Procedure (per persona)

1. **Onboarding (2 min):** Brief the respondent on their role and the 3–5
   core tasks they will perform (see "Key journeys" above).
2. **Task execution (7 min):** The respondent completes their key journeys
   unaided. The facilitator observes silently and notes any friction points
   (for qualitative context — not scored).
3. **Survey (3 min):** Immediately after task completion, the respondent
   fills in the 10-item SUS form **while the experience is still fresh**.
   Emphasize:
   - Rate your **overall impression**, not a specific screen.
   - There are no right/wrong answers.
   - Use the full 1–5 range.
4. **Record:** Enter the 10 responses into the scoring script:

   ```sh
   cd tests/usability
   python sus_scoring.py <r1> <r2> <r3> <r4> <r5> <r6> <r7> <r8> <r9> <r10>
   ```

   Example (Principal, very positive):
   ```sh
   python sus_scoring.py 5 1 5 1 4 1 5 1 5 2
   # → SUS score: 97.5 / 100 — Excellent (world class)
   ```

### Aggregation (after all 5 personas)

```python
from sus_scoring import score, score_mean, passes_release_gate, interpret

responses = {
    "principal":          [5, 1, 5, 1, 4, 1, 5, 1, 5, 2],
    "admin_finance":      [4, 2, 4, 2, 4, 2, 4, 2, 4, 2],
    "teacher":            [4, 2, 5, 1, 4, 2, 4, 2, 4, 2],
    "enrolled_parent":    [5, 1, 4, 2, 5, 1, 5, 1, 5, 2],
    "prospective_parent": [4, 2, 5, 1, 4, 2, 5, 1, 4, 2],
}

scores = {k: score(v) for k, v in responses.items()}
mean_sus = score_mean(list(responses.values()))

print(f"{'Persona':<22} {'Score':>6}  Interpretation")
print("-" * 60)
for persona, s in scores.items():
    print(f"{persona:<22} {s:>6.1f}  {interpret(s)}")
print("-" * 60)
print(f"{'MEAN':<22} {mean_sus:>6.1f}  {interpret(mean_sus)}")
print(f"Release gate (≥ 75.0): {'PASS ✅' if passes_release_gate(mean_sus) else 'FAIL ❌'}")
```

### Recording results

Save the raw responses + computed scores to:

```
tests/usability/results/sus_results_<date>.md
```

Format:

```markdown
# SUS Results — <date>

| Persona | R1 | R2 | R3 | R4 | R5 | R6 | R7 | R8 | R9 | R10 | Score |
|---------|----|----|----|----|----|----|----|----|----|----|----|
| Principal | 5 | 1 | 5 | 1 | 4 | 1 | 5 | 1 | 5 | 2 | 97.5 |
| ... | ... | ... | ... | ... | ... | ... | ... | ... | ... | ... | ... |
| **Mean** | | | | | | | | | | | **XX.X** |

**Release gate (≥ 75.0): PASS / FAIL**
```

---

## Scoring function reference

See `sus_scoring.py` for the implementation. Key API:

| Function | Description |
|----------|-------------|
| `score(responses: list[int]) -> float` | Compute SUS score (0–100) from 10 Likert values |
| `score_mean(responses_list: list[list[int]]) -> float` | Mean SUS across respondents |
| `passes_release_gate(mean: float) -> bool` | Check mean ≥ 75.0 |
| `interpret(score: float) -> str` | Qualitative band |
