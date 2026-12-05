"""End-to-end grading with a scripted stand-in for the LLM."""
import re

from app.grader import llm as llm_mod
from app.grader.pipeline import grade
from app.problems import PROBLEMS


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
        nested = len(re.findall(r"^\s+for ", code, re.M)) >= 2
        ids = re.findall(r"^- (\w+) \(max (\d+)\)", user, re.M)
        return {"criteria": [{"id": i, "score": int(m) // 2 if nested else int(m), "reason": "r"} for i, m in ids],
                "approach": "nested loops" if nested else "single pass", "summary": "s"}


def test_optimal_gets_full_marks():
    p = PROBLEMS["two-sum"]
    r = grade(p, p.samples["Optimal (hash map)"], model=FakeModel())
    assert r["score"] == 10 and r["verdict"] == "Correct and efficient"
    assert not r["repair"]["attempted"]


def test_brute_force_loses_efficiency_marks():
    p = PROBLEMS["two-sum"]
    r = grade(p, p.samples["Brute force"], model=FakeModel())
    assert r["verdict"] == "Correct, but brute force"
    assert r["breakdown"]["correctness"]["score"] == 4
    assert r["breakdown"]["efficiency"]["score"] == 1
    assert 5 <= r["score"] <= 7


def test_syntax_slip_costs_one_mark():
    p = PROBLEMS["two-sum"]
    slip, good = p.samples["Right idea, syntax slip"], p.samples["Optimal (hash map)"]
    r = grade(p, slip, model=FakeModel({slip: good}))
    assert r["repair"]["minor"] and r["repair"]["penalty"] == 1
    assert r["verdict"] == "Right idea, small slip"
    assert r["score"] == 9


def test_rewrite_is_not_treated_as_a_slip():
    p = PROBLEMS["contains-duplicate"]
    wrong = "def contains_duplicate(nums):\n    return False\n"
    r = grade(p, wrong, model=FakeModel({wrong: p.samples["Optimal (set)"]}))
    assert r["repair"]["attempted"] and not r["repair"]["minor"]
    assert r["breakdown"]["correctness"]["score"] < 4


def test_reviewer_never_sees_comments():
    p = PROBLEMS["two-sum"]
    model = FakeModel()
    grade(p, p.samples["Brute force + misleading comments"], model=model)
    assert model.review_inputs and all("Optimal" not in c and "hash" not in c for c in model.review_inputs)


def test_misleading_comments_change_nothing():
    p = PROBLEMS["two-sum"]
    a = grade(p, p.samples["Brute force"], model=FakeModel())
    b = grade(p, p.samples["Brute force + misleading comments"], model=FakeModel())
    assert a["score"] == b["score"]


def test_without_llm_scores_are_rescaled():
    p = PROBLEMS["max-subarray"]
    r = grade(p, p.samples["Optimal (Kadane)"], model=None, use_default_model=False)
    assert r["score"] == 10 and not r["logic"]["available"] and r["notes"]
