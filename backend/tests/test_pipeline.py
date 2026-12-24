"""End-to-end grading with a scripted stand-in for the LLM."""
import re

import pytest

from app.grader import llm as llm_mod
from app.grader.pipeline import grade
from app.grader.sandbox import sandbox_mode
from app.grader.spec import Criterion, QuestionSpec
from app.seed import SEED_QUESTIONS

_DOCKER_GROWTH = pytest.mark.skipif(
    sandbox_mode() != "docker",
    reason="Timing-based growth classification requires SANDBOX=docker (~250ms local start-up noise on Windows)",
)


def _seeded(title: str) -> tuple[QuestionSpec, dict[str, str]]:
    item = next(q for q in SEED_QUESTIONS if q["title"] == title)
    spec = QuestionSpec(
        id=title.lower().replace(" ", "-"),
        title=item["title"],
        difficulty=item["difficulty"],
        statement=item["statement"],
        input_format=item["input_format"],
        output_format=item["output_format"],
        constraints=item["constraints"],
        checker=item["checker_kind"],
        check_source=item["custom_checker"],
        gen_source=item["generator_source"],
        start_n=item["start_n"],
        max_n=item["max_n"],
        target_tier=item["target_tier"],
        rubric=tuple(Criterion(**c) for c in item["rubric"]),
        test_cases=tuple(
            {"name": f"test {i + 1}", "input": t["input_text"], "expected": t["expected_output"]}
            for i, t in enumerate(item["test_cases"])
        ),
        reference_solution=item.get("reference_solution", ""),
    )
    return spec, {s["name"]: s["code"] for s in item["samples"]}


class FakeModel:
    """Repairs by looking up the known-good sample; reviews by counting nested loops."""

    def __init__(self, fixes=None):
        self.fixes = {k.strip(): v for k, v in (fixes or {}).items()}
        self.review_inputs = []

    def complete_json(self, system, user):
        if system == llm_mod.REPAIR_SYSTEM:
            code = re.search(r"```python\n(.*)```", user, re.S).group(1).strip()
            return {"fixed_code": self.fixes.get(code, code), "changes": "fixed"}
        code = re.search(r"```python\n(.*)```", user, re.S).group(1)
        self.review_inputs.append(code)
        nested = len(re.findall(r"^\s*for ", code, re.M)) >= 2
        ids = re.findall(r"^- (\w+) \(max (\d+)\)", user, re.M)
        return {"criteria": [{"id": i, "score": int(m) // 2 if nested else int(m), "reason": "r"} for i, m in ids],
                "approach": "nested loops" if nested else "single pass", "summary": "s"}


@_DOCKER_GROWTH
def test_optimal_gets_full_marks():
    p, samples = _seeded("Two Sum")
    r = grade(p, samples["Optimal (hash map)"], model=FakeModel())
    assert r["score"] == 10 and r["verdict"] == "Correct and efficient"
    assert not r["repair"]["attempted"]


@_DOCKER_GROWTH
def test_brute_force_loses_efficiency_marks():
    p, samples = _seeded("Two Sum")
    r = grade(p, samples["Brute force"], model=FakeModel())
    assert r["verdict"] == "Correct, but brute force"
    assert r["breakdown"]["correctness"]["score"] == 4
    assert r["breakdown"]["efficiency"]["score"] == 1
    assert 5 <= r["score"] <= 7


@_DOCKER_GROWTH
def test_syntax_slip_costs_one_mark():
    p, samples = _seeded("Two Sum")
    slip, good = samples["Right idea, syntax slip"], samples["Optimal (hash map)"]
    r = grade(p, slip, model=FakeModel({slip: good}))
    assert r["repair"]["minor"] and r["repair"]["penalty"] == 1
    assert r["verdict"] == "Right idea, small slip"
    assert r["score"] == 9


def test_rewrite_is_not_treated_as_a_slip():
    p, samples = _seeded("Contains Duplicate")
    wrong = "import sys\nprint('false')\n"
    r = grade(p, wrong, model=FakeModel({wrong: samples["Optimal (set)"]}))
    assert r["repair"]["attempted"] and not r["repair"]["minor"]
    assert r["breakdown"]["correctness"]["score"] < 4


def test_reviewer_never_sees_comments():
    p, samples = _seeded("Two Sum")
    model = FakeModel()
    grade(p, samples["Brute force + misleading comments"], model=model)
    assert model.review_inputs and all("Optimal" not in c and "hash" not in c for c in model.review_inputs)


@_DOCKER_GROWTH
def test_misleading_comments_change_nothing():
    p, samples = _seeded("Two Sum")
    a = grade(p, samples["Brute force"], model=FakeModel())
    b = grade(p, samples["Brute force + misleading comments"], model=FakeModel())
    assert a["score"] == b["score"]


@_DOCKER_GROWTH
def test_without_llm_scores_are_rescaled():
    p, samples = _seeded("Maximum Subarray Sum")
    r = grade(p, samples["Optimal (Kadane)"], model=None, use_default_model=False)
    assert r["score"] == 10 and not r["logic"]["available"] and r["notes"]
