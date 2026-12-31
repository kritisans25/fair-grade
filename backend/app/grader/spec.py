"""Immutable question specification passed to the grading pipeline."""
from __future__ import annotations

from dataclasses import dataclass

# Complexity tiers, cheapest first. A solution earns full efficiency credit
# when its measured tier is at or below the question's target tier.
TIERS = ["O(1) / O(log n)", "O(n)", "O(n log n)", "O(n²)", "O(n³) or worse"]


@dataclass(frozen=True)
class Criterion:
    id: str
    description: str
    points: int


@dataclass(frozen=True)
class QuestionSpec:
    """Plain read-only snapshot of a question and its tests for grading."""

    id: int | str
    title: str
    difficulty: str
    statement: str
    input_format: str
    output_format: str
    constraints: str
    checker: str
    check_source: str | None
    gen_source: str
    start_n: int
    max_n: int
    target_tier: int
    rubric: tuple[Criterion, ...]
    test_cases: tuple[dict, ...]
    language: str = "python"
    reference_solution: str = ""
    reference_language: str = "python"

    def tests(self) -> list[dict]:
        return [dict(t) for t in self.test_cases]
