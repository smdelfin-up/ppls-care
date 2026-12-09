"""P-9.14 — System Usability Scale (SUS) scoring.

The SUS is a 10-item, 5-point Likert-scale questionnaire that produces a
0–100 usability score.  Odd-numbered items (1, 3, 5, 7, 9) are positively
worded; even-numbered items (2, 4, 6, 8, 10) are negatively worded.

Scoring formula (per item, response is 1–5):
    odd  items:  (response - 1) * 2.5
    even items:  (5 - response) * 2.5

Total SUS score = sum of all 10 item scores, clamped to [0, 100].

Release gate: mean SUS >= 75.0 across all 5 personas.
"""

from __future__ import annotations

from collections.abc import Sequence

# The 10 standard SUS items (1-indexed).
SUS_ITEMS: list[str] = [
    "I think that this system is easy to use.",
    "I found this system unnecessarily complex.",
    "I thought this system was easy to learn.",
    "I think that I needed the help of a technical person to use this system.",
    "I found that the functions in this system were well integrated.",
    "I found this system very inconsistent.",
    "I would imagine that most people would learn to use this system quickly.",
    "I found this system very difficult to use.",
    "I felt confident using this system.",
    "I needed to learn a lot of things before I could get going with this system.",
]

# Likert scale anchors.
LIKERT_SCALE = {
    1: "Strongly Disagree",
    2: "Disagree",
    3: "Neutral",
    4: "Agree",
    5: "Strongly Agree",
}

# Release gate threshold.
RELEASE_GATE_MEAN: float = 75.0


def score(responses: Sequence[int]) -> float:
    """Compute the SUS score (0–100) from 10 Likert responses (1–5).

    Args:
        responses: A sequence of exactly 10 integers, each in [1, 5].
            Index 0 = item 1, index 9 = item 10.

    Returns:
        The SUS score as a float in [0.0, 100.0].

    Raises:
        ValueError: If the input does not have exactly 10 items.
    """
    if len(responses) != 10:
        raise ValueError(
            f"Expected exactly 10 responses, got {len(responses)}"
        )

    total = 0.0
    for i, r in enumerate(responses):
        if i % 2 == 0:
            # Odd-numbered items (1, 3, 5, 7, 9) — positively worded.
            total += (r - 1) * 2.5
        else:
            # Even-numbered items (2, 4, 6, 8, 10) — negatively worded.
            total += (5 - r) * 2.5

    # Clamp to valid range (guards against out-of-scale inputs).
    return max(0.0, min(100.0, total))


def score_mean(responses_list: list[Sequence[int]]) -> float:
    """Compute the mean SUS score across multiple respondents.

    Args:
        responses_list: A list of response sequences (one per persona).

    Returns:
        The mean SUS score as a float in [0.0, 100.0].

    Raises:
        ValueError: If the list is empty.
    """
    if not responses_list:
        raise ValueError("responses_list must not be empty")
    scores = [score(r) for r in responses_list]
    return sum(scores) / len(scores)


def passes_release_gate(mean_score: float) -> bool:
    """Check whether the mean SUS score meets the release gate (>= 75.0)."""
    return mean_score >= RELEASE_GATE_MEAN


def interpret(score_value: float) -> str:
    """Return a qualitative interpretation of a SUS score.

    Based on the standard SUS interpretation bands:
        >= 80  : Excellent (world class)
        >= 75  : Good
        >= 68  : OK (marginal)
        >= 50  : Below average
        >= 30  : Poor
        <  30  : Very poor (unacceptable)
    """
    if score_value >= 80:
        return "Excellent (world class)"
    elif score_value >= 75:
        return "Good"
    elif score_value >= 68:
        return "OK (marginal)"
    elif score_value >= 50:
        return "Below average"
    elif score_value >= 30:
        return "Poor"
    else:
        return "Very poor (unacceptable)"


# ---------------------------------------------------------------------------
# CLI entry point: score a single respondent from command-line args
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    import sys

    if len(sys.argv) == 11:
        try:
            resp = [int(x) for x in sys.argv[1:]]
        except ValueError:
            print("Error: all arguments must be integers (1-5).", file=sys.stderr)
            sys.exit(1)
        s = score(resp)
        print(f"SUS score: {s:.1f} / 100 — {interpret(s)}")
    else:
        print(
            "Usage: python sus_scoring.py <r1> <r2> ... <r10>\n"
            "  Each ri is a Likert response (1=Strongly Disagree … 5=Strongly Agree).\n"
            "  Example: python sus_scoring.py 4 1 5 1 4 1 5 1 4 1",
            file=sys.stderr,
        )
        sys.exit(1)
