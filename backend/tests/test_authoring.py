"""Authoring, verification gates (G1-G7), repair loop, background jobs, and edit reset tests."""
from __future__ import annotations

import copy
import time

from fastapi.testclient import TestClient
import pytest

from app.config import Settings, settings
from app.grader import authoring
from app.grader import llm as llm_mod
from app.grader.authoring import (
    AuthoringError,
    check_g7_rubric,
    draft_question,
    generate_and_verify,
)
from app.grader.llm import LLMCallRecord, LLMJSONError
from app.grader.sandbox import sandbox_mode, verify_timeout_for_mode
from app.main import app

_DOCKER_TIMING = pytest.mark.skipif(
    sandbox_mode() != "docker",
    reason="Timing-based G5/G6 gates require SANDBOX=docker (~250ms local start-up noise on Windows)",
)


GOOD_REF = (
    "import sys\n"
    "data = sys.stdin.read().split()\n"
    "if not data:\n"
    "    sys.exit(0)\n"
    "n = int(data[0])\n"
    "nums = [int(x) for x in data[1:1 + n]]\n"
    "print('true' if len(set(nums)) != len(nums) else 'false')\n"
)

BAD_REF_OFF_BY_ONE = (
    "import sys\n"
    "data = sys.stdin.read().split()\n"
    "n = int(data[0])\n"
    "nums = [int(x) for x in data[1:1 + n]]\n"
    "seen = set()\n"
    "dup = False\n"
    "for i in range(max(0, n - 1)):\n"  # bug: ignores the last element!
    "    if nums[i] in seen:\n"
    "        dup = True\n"
    "        break\n"
    "    seen.add(nums[i])\n"
    "print('true' if dup else 'false')\n"
)

SLOW_BRUTE = (
    "import sys\n"
    "data = sys.stdin.read().split()\n"
    "n = int(data[0])\n"
    "nums = [int(x) for x in data[1:1 + n]]\n"
    "dup = False\n"
    "for i in range(n):\n"
    "    for j in range(i + 1, n):\n"
    "        if nums[i] == nums[j]:\n"
    "            dup = True\n"
    "            break\n"
    "    if dup:\n"
    "        break\n"
    "print('true' if dup else 'false')\n"
)

GEN_SMALL = (
    "def gen_small(rng):\n"
    "    n = rng.randint(1, 10)\n"
    "    if rng.random() < 0.5 and n >= 2:\n"
    "        nums = [rng.randint(-5, 5) for _ in range(n - 1)]\n"
    "        nums.append(nums[0])\n"
    "        return f'{n}\\n' + ' '.join(map(str, nums)) + '\\n'\n"
    "    nums = [rng.randint(-20, 20) for _ in range(n)]\n"
    "    return f'{n}\\n' + ' '.join(map(str, nums)) + '\\n'\n"
)

GEN_WORST = (
    "def gen(n, rng):\n"
    "    return f'{n}\\n' + ' '.join(str(i) for i in range(n)) + '\\n'\n"
)

VALIDATE = (
    "def validate(input_text):\n"
    "    parts = input_text.split()\n"
    "    if not parts:\n"
    "        return False\n"
    "    try:\n"
    "        n = int(parts[0])\n"
    "        if not (1 <= n <= 100000):\n"
    "            return False\n"
    "        if len(parts) != 1 + n:\n"
    "            return False\n"
    "        for x in parts[1:]:\n"
    "            v = int(x)\n"
    "            if not (-10**9 <= v <= 10**9):\n"
    "                return False\n"
    "        return True\n"
    "    except ValueError:\n"
    "        return False\n"
)


def _canned_draft() -> dict:
    return {
        "title": "Contains Duplicate",
        "difficulty": "Easy",
        "statement": "Given n integers, print true if any value appears at least twice, else false.",
        "input_format": "Line 1: n\nLine 2: n space-separated integers",
        "output_format": "true or false",
        "constraints": "1 <= n <= 100000, -10^9 <= a[i] <= 10^9",
        "starter": "import sys\n",
        "sample_tests": [
            {"input_text": "4\n1 2 3 1\n", "expected_output": "true"},
            {"input_text": "3\n1 2 3\n", "expected_output": "false"},
        ],
        "edge_case_inputs": [
            "1\n0\n",
            "1\n-1000000000\n",
            "1\n1000000000\n",
            "2\n5 5\n",
            "2\n5 -5\n",
            "3\n0 0 0\n",
            "4\n1 2 3 4\n",
            "5\n1 2 3 4 1\n",
            "5\n9 8 7 6 6\n",
            "6\n-1 -2 -3 -4 -5 -1\n",
        ],
        "reference_solution": GOOD_REF,
        "brute_force_solution": SLOW_BRUTE,
        "gen_small_source": GEN_SMALL,
        "gen_source": GEN_WORST,
        "validate_source": VALIDATE,
        "checker_kind": "tokens",
        "custom_checker": None,
        "start_n": 128,
        "max_n": 20000,
        "target_tier": 1,
        "rubric": [
            {"id": "tracking", "description": "Uses a set or hash map to track seen values", "points": 4},
            {"id": "early_stop", "description": "Detects duplicates without comparing all pairs", "points": 4},
            {"id": "edge_cases", "description": "Handles single-element and negative inputs", "points": 2},
        ],
    }


class FakeAuthorModel:
    """Scripted JSON model returning canned responses and recording prompts."""

    def __init__(self, responses: list[dict | str | Exception], model_name: str = "fake-gpt"):
        self.responses = list(responses)
        self.model = model_name
        self.calls: list[tuple[str, str, str]] = []

    def complete_json_with_usage(self, system: str, user: str, purpose: str = "general"):
        self.calls.append((purpose, system, user))
        if not self.responses:
            raise AssertionError(f"FakeAuthorModel ran out of responses on call {purpose}")
        item = self.responses.pop(0)
        rec = LLMCallRecord(
            purpose=purpose,
            model=self.model,
            prompt_tokens=100,
            completion_tokens=200,
            total_tokens=300,
            elapsed_s=0.123,
            ok=True,
        )
        if isinstance(item, Exception):
            raise item
        if isinstance(item, str):
            raise LLMJSONError(
                "Model did not return valid JSON",
                record=LLMCallRecord(
                    purpose=purpose,
                    model=self.model,
                    prompt_tokens=50,
                    completion_tokens=20,
                    total_tokens=70,
                    elapsed_s=0.05,
                    ok=False,
                    error="Model did not return valid JSON",
                ),
                raw_text=item,
            )
        return copy.deepcopy(item), rec


def test_verify_timeout_defaults():
    assert verify_timeout_for_mode("local") == 300.0
    assert verify_timeout_for_mode("docker") == 180.0


def test_cross_check_and_g8_counts_config(monkeypatch):
    # conftest configures faster test-suite counts
    assert settings.cross_check_count == 30
    assert settings.checker_strictness_count == 10
    # Production defaults remain 300 and 20
    monkeypatch.delenv("CROSS_CHECK_COUNT", raising=False)
    monkeypatch.delenv("CHECKER_STRICTNESS_COUNT", raising=False)
    prod = Settings()
    assert prod.cross_check_count == 300
    assert prod.checker_strictness_count == 20


def test_g7_rubric_rules():
    ok = check_g7_rubric(_canned_draft()["rubric"])
    assert ok["passed"] and ok["total_points"] == 10

    too_few = check_g7_rubric([
        {"id": "a", "description": "One", "points": 5},
        {"id": "b", "description": "Two", "points": 5},
    ])
    assert not too_few["passed"]

    syntax_bad = check_g7_rubric([
        {"id": "a", "description": "Proper indentation and syntax", "points": 4},
        {"id": "b", "description": "Uses hash set lookup", "points": 3},
        {"id": "c", "description": "Handles empty input", "points": 3},
    ])
    assert not syntax_bad["passed"] and "indentation" in syntax_bad["detail"].lower()

    dup_bad = check_g7_rubric([
        {"id": "a", "description": "Same text", "points": 4},
        {"id": "b", "description": "Same text", "points": 3},
        {"id": "c", "description": "Handles boundary values", "points": 3},
    ])
    assert not dup_bad["passed"] and "duplicate" in dup_bad["detail"].lower()

    total_bad = check_g7_rubric([
        {"id": "a", "description": "First idea", "points": 1},
        {"id": "b", "description": "Second idea", "points": 2},
        {"id": "c", "description": "Third idea", "points": 2},
    ])
    assert not total_bad["passed"] and "between 6 and 20" in total_bad["detail"]


def test_invalid_json_retries_once():
    model = FakeAuthorModel(["not json {", _canned_draft()])
    draft, usage = draft_question("Contains Duplicate problem", model)
    assert draft.title == "Contains Duplicate"
    assert [u["purpose"] for u in usage] == ["draft", "draft_retry"]

    failing_model = FakeAuthorModel(["bad 1", "bad 2"])
    with pytest.raises(AuthoringError) as exc_info:
        draft_question("Contains Duplicate problem", failing_model)
    assert len(exc_info.value.usage) == 2


@_DOCKER_TIMING
def test_correct_canned_draft_reaches_verified():
    model = FakeAuthorModel([_canned_draft()])
    res = generate_and_verify("Contains Duplicate problem", model)
    gates = res["gates"]
    assert res["verified"], {k: v["detail"] for k, v in gates.items() if not v["passed"]}
    assert all(gates[k]["passed"] for k in ("G1", "G2", "G3", "G4", "G5", "G7", "G8"))
    assert gates["G6"]["passed"] is True
    assert not res["repair_attempted"]
    assert len(res["llm_usage"]) == 1
    assert res["llm_usage"][0]["model"] == "fake-gpt"
    assert res["llm_usage"][0]["total_tokens"] == 300


def test_off_by_one_reference_caught_by_g3_and_repaired():
    broken = _canned_draft()
    broken["reference_solution"] = BAD_REF_OFF_BY_ONE
    fixed = _canned_draft()
    model = FakeAuthorModel([broken, fixed])

    res = generate_and_verify("Contains Duplicate problem", model)
    assert res["repair_attempted"] is True
    assert "G3" in res["repaired_from_gates"]
    for gid in ("G1", "G2", "G3", "G4", "G7", "G8"):
        assert res["gates"][gid]["passed"] is True, res["gates"][gid]["detail"]
    if sandbox_mode() == "docker":
        assert res["verified"] is True

    # Verify the repair prompt included G3 failure + counterexample.
    repair_call = model.calls[1]
    assert repair_call[0] == "repair"
    assert "G3" in repair_call[2]
    assert "counterexample" in repair_call[2].lower()
    assert [u["purpose"] for u in res["llm_usage"]] == ["draft", "repair"]


def test_off_by_one_reference_without_repair_fails_g3_with_counterexample():
    broken = _canned_draft()
    broken["reference_solution"] = BAD_REF_OFF_BY_ONE
    res = authoring.run_all_gates(
        reference_solution=broken["reference_solution"],
        brute_force_solution=broken["brute_force_solution"],
        gen_small_source=broken["gen_small_source"],
        gen_source=broken["gen_source"],
        validate_source=broken["validate_source"],
        checker_kind="tokens",
        custom_checker=None,
        samples=broken["sample_tests"],
        edge_cases=broken["edge_case_inputs"],
        extra_tests=None,
        start_n=128,
        max_n=20000,
        rubric=broken["rubric"],
    )
    assert not res["verified"]
    g3 = res["gates"]["G3"]
    assert not g3["passed"]
    assert g3["counterexample"] is not None
    assert g3["counterexample"]["reference_output"] != g3["counterexample"]["brute_output"]


def test_disagreeing_recruiter_sample_fails_g1():
    d = _canned_draft()
    bad_samples = [
        {"input_text": "4\n1 2 3 1\n", "expected_output": "false"},  # disagrees with reference!
    ]
    res = authoring.run_all_gates(
        reference_solution=d["reference_solution"],
        brute_force_solution=d["brute_force_solution"],
        gen_small_source=d["gen_small_source"],
        gen_source=d["gen_source"],
        validate_source=d["validate_source"],
        checker_kind="tokens",
        custom_checker=None,
        samples=bad_samples,
        edge_cases=d["edge_case_inputs"],
        extra_tests=None,
        start_n=128,
        max_n=20000,
        rubric=d["rubric"],
    )
    assert not res["verified"]
    g1 = res["gates"]["G1"]
    assert not g1["passed"]
    assert g1["counterexample"]["expected"] == "false"
    assert g1["counterexample"]["reference_output"] == "true"


@_DOCKER_TIMING
def test_same_speed_brute_force_triggers_g6_warning():
    d = _canned_draft()
    res = authoring.run_all_gates(
        reference_solution=d["reference_solution"],
        brute_force_solution=d["reference_solution"],  # identical speed!
        gen_small_source=d["gen_small_source"],
        gen_source=d["gen_source"],
        validate_source=d["validate_source"],
        checker_kind="tokens",
        custom_checker=None,
        samples=d["sample_tests"],
        edge_cases=d["edge_case_inputs"],
        extra_tests=None,
        start_n=128,
        max_n=20000,
        rubric=d["rubric"],
    )
    g6 = res["gates"]["G6"]
    assert g6["passed"] is False
    assert g6["warning"] is True
    assert "will not tell good from bad answers" in g6["detail"].lower()
    # G1-G5 and G7 pass, so question can still reach verified with warning.
    assert res["verified"] is True


def test_input_outside_constraints_fails_g2():
    d = _canned_draft()
    bad_edges = list(d["edge_case_inputs"])
    bad_edges[0] = "0\n\n"  # violates 1 <= n <= 100000
    res = authoring.run_all_gates(
        reference_solution=d["reference_solution"],
        brute_force_solution=d["brute_force_solution"],
        gen_small_source=d["gen_small_source"],
        gen_source=d["gen_source"],
        validate_source=d["validate_source"],
        checker_kind="tokens",
        custom_checker=None,
        samples=d["sample_tests"],
        edge_cases=bad_edges,
        extra_tests=None,
        start_n=128,
        max_n=20000,
        rubric=d["rubric"],
    )
    assert not res["verified"]
    g2 = res["gates"]["G2"]
    assert not g2["passed"]
    assert g2["failed_count"] >= 1
    assert g2["counterexample"]["source"] == "edge #1"


def test_api_edit_reset_publish_guard_and_isolation(db_session):
    from app.models import Question
    from sqlmodel import select

    alice = TestClient(app)
    bob = TestClient(app)
    alice.post("/api/auth/signup", json={
        "email": "alice@example.com", "name": "Alice", "password": "password123",
    })
    bob.post("/api/auth/signup", json={
        "email": "bob@example.com", "name": "Bob", "password": "password123",
    })

    d = _canned_draft()
    created = alice.post("/api/questions", json={
        "title": d["title"],
        "difficulty": d["difficulty"],
        "statement": d["statement"],
        "input_format": d["input_format"],
        "output_format": d["output_format"],
        "constraints": d["constraints"],
        "checker_kind": d["checker_kind"],
        "generator_source": d["gen_source"],
        "start_n": d["start_n"],
        "max_n": d["max_n"],
        "target_tier": d["target_tier"],
        "rubric": d["rubric"],
        "reference_solution": d["reference_solution"],
        "status": "draft",
        "test_cases": [{"input_text": "4\n1 2 3 1\n", "expected_output": "true", "is_sample": True, "order": 0}],
    })
    assert created.status_code == 201
    qid = created.json()["id"]
    tid = created.json()["test_cases"][0]["id"]

    # Draft cannot be published; Bob gets 404 on verify/publish.
    assert alice.post(f"/api/questions/{qid}/publish").status_code == 400
    assert bob.post(f"/api/questions/{qid}/verify").status_code == 404
    assert bob.post(f"/api/questions/{qid}/publish").status_code == 404

    # Simulate a previously verified question, then verify editing reference resets to draft.
    q = db_session.exec(select(Question).where(Question.id == qid)).first()
    assert q is not None
    q.status = "verified"
    q.verification_results = {"verified": True, "stale": False, "gates": {}}
    db_session.add(q)
    db_session.commit()

    patched = alice.patch(f"/api/questions/{qid}", json={
        "reference_solution": d["reference_solution"] + "# edited\n",
    })
    assert patched.status_code == 200
    assert patched.json()["status"] == "draft"
    assert patched.json()["verification_results"]["stale"] is True
    assert alice.post(f"/api/questions/{qid}/publish").status_code == 400

    # Test edit also resets verified -> draft.
    db_session.refresh(q)
    q.status = "verified"
    q.verification_results = {"verified": True, "stale": False, "gates": {}}
    db_session.add(q)
    db_session.commit()
    assert alice.patch(f"/api/questions/{qid}/tests/{tid}", json={"expected_output": "false"}).status_code == 200
    assert alice.get(f"/api/questions/{qid}").json()["status"] == "draft"


@_DOCKER_TIMING
def test_api_generate_edit_reset_publish_and_isolation(db_session, monkeypatch):
    fake = FakeAuthorModel([_canned_draft()])
    monkeypatch.setattr(llm_mod, "default_model", lambda: fake)

    alice = TestClient(app)
    bob = TestClient(app)
    alice.post("/api/auth/signup", json={
        "email": "alice@example.com", "name": "Alice", "password": "password123",
    })
    bob.post("/api/auth/signup", json={
        "email": "bob@example.com", "name": "Bob", "password": "password123",
    })

    gen_resp = alice.post("/api/questions/generate", json={
        "raw_text": "Given n integers, print true if any duplicate exists, else false.",
        "sample_tests": [{"input_text": "4\n1 2 3 1\n", "expected_output": "true"}],
    })
    assert gen_resp.status_code == 202
    job_id = gen_resp.json()["id"]

    # Bob cannot inspect Alice's job.
    assert bob.get(f"/api/jobs/{job_id}").status_code == 404

    # Wait for background job to finish.
    deadline = time.monotonic() + 180.0
    job = None
    while time.monotonic() < deadline:
        r = alice.get(f"/api/jobs/{job_id}")
        assert r.status_code == 200
        job = r.json()
        if job["status"] in ("done", "failed"):
            break
        time.sleep(0.2)
    assert job is not None and job["status"] == "done", f"Job failed: {job}"
    qid = job["question_id"]
    assert qid is not None

    detail = alice.get(f"/api/questions/{qid}").json()
    assert detail["status"] == "verified"
    assert detail["llm_summary"]["total_tokens"] == 300
    assert detail["llm_summary"]["calls"] == 1
    assert detail["verification_results"]["gates"]["G1"]["passed"] is True

    # Bob cannot verify or publish Alice's question.
    assert bob.post(f"/api/questions/{qid}/verify").status_code == 404
    assert bob.post(f"/api/questions/{qid}/publish").status_code == 404

    # Editing reference_solution resets status back to draft and blocks publish.
    patched = alice.patch(f"/api/questions/{qid}", json={
        "reference_solution": detail["reference_solution"] + "# edited\n",
    })
    assert patched.status_code == 200
    assert patched.json()["status"] == "draft"
    assert patched.json()["verification_results"]["stale"] is True
    assert alice.post(f"/api/questions/{qid}/publish").status_code == 400

    # Re-run checks via background verify endpoint -> back to verified -> publish works.
    v_resp = alice.post(f"/api/questions/{qid}/verify")
    assert v_resp.status_code == 202
    vid = v_resp.json()["id"]
    deadline = time.monotonic() + 180.0
    vjob = None
    while time.monotonic() < deadline:
        vjob = alice.get(f"/api/jobs/{vid}").json()
        if vjob["status"] in ("done", "failed"):
            break
        time.sleep(0.2)
    assert vjob is not None and vjob["status"] == "done", vjob
    assert alice.get(f"/api/questions/{qid}").json()["status"] == "verified"

    pub = alice.post(f"/api/questions/{qid}/publish")
    assert pub.status_code == 200
    assert pub.json()["status"] == "published"


SUBARRAY_REF = (
    "import sys\n"
    "data = list(map(int, sys.stdin.read().split()))\n"
    "n, k = data[0], data[1]\n"
    "nums = data[2:2 + n]\n"
    "seen = {0: 0}\n"
    "pref = 0\n"
    "for i, x in enumerate(nums, 1):\n"
    "    pref += x\n"
    "    if pref - k in seen:\n"
    "        print(seen[pref - k] + 1, i)\n"
    "        break\n"
    "    if pref not in seen:\n"
    "        seen[pref] = i\n"
    "else:\n"
    "    print(-1)\n"
)

SUBARRAY_BRUTE = (
    "import sys\n"
    "data = list(map(int, sys.stdin.read().split()))\n"
    "n, k = data[0], data[1]\n"
    "nums = data[2:2 + n]\n"
    "found = False\n"
    "for l in range(n):\n"
    "    s = 0\n"
    "    for r in range(l, n):\n"
    "        s += nums[r]\n"
    "        if s == k:\n"
    "            print(l + 1, r + 1)\n"
    "            found = True\n"
    "            break\n"
    "    if found:\n"
    "        break\n"
    "if not found:\n"
    "    print(-1)\n"
)

SUBARRAY_CHECKER = (
    "def check(input_text, expected_text, output_text):\n"
    "    data = list(map(int, input_text.split()))\n"
    "    n, k = data[0], data[1]\n"
    "    nums = data[2:2 + n]\n"
    "    out = output_text.split()\n"
    "    exp = expected_text.split()\n"
    "    if not out:\n"
    "        return False\n"
    "    if exp == ['-1']:\n"
    "        return out == ['-1']\n"
    "    if len(out) != 2:\n"
    "        return False\n"
    "    try:\n"
    "        l, r = int(out[0]), int(out[1])\n"
    "    except ValueError:\n"
    "        return False\n"
    "    if not (1 <= l <= r <= n):\n"
    "        return False\n"
    "    return sum(nums[l - 1:r]) == k\n"
)

SUBARRAY_GEN_SMALL = (
    "def gen_small(rng):\n"
    "    n = rng.randint(1, 10)\n"
    "    nums = [rng.randint(-10, 10) for _ in range(n)]\n"
    "    if rng.random() < 0.7:\n"
    "        l = rng.randint(0, n - 1)\n"
    "        r = rng.randint(l, n - 1)\n"
    "        k = sum(nums[l:r + 1])\n"
    "    else:\n"
    "        k = rng.randint(-50, 50)\n"
    "    return f'{n} {k}\\n' + ' '.join(map(str, nums)) + '\\n'\n"
)

SUBARRAY_GEN_WORST = (
    "def gen(n, rng):\n"
    "    nums = [1] * n\n"
    "    k = 10**12\n"
    "    return f'{n} {k}\\n' + ' '.join(map(str, nums)) + '\\n'\n"
)

SUBARRAY_VALIDATE = (
    "def validate(input_text):\n"
    "    parts = input_text.split()\n"
    "    if len(parts) < 3:\n"
    "        return False\n"
    "    try:\n"
    "        n, k = int(parts[0]), int(parts[1])\n"
    "        if not (1 <= n <= 200000 and -10**14 <= k <= 10**14):\n"
    "            return False\n"
    "        if len(parts) != 2 + n:\n"
    "            return False\n"
    "        for x in parts[2:]:\n"
    "            if not (-10**9 <= int(x) <= 10**9):\n"
    "                return False\n"
    "        return True\n"
    "    except ValueError:\n"
    "        return False\n"
)


def _subarray_draft(custom_checker: str) -> dict:
    return {
        "title": "Subarray with Exact Sum",
        "difficulty": "Medium",
        "statement": "Print 1-based l r for any contiguous subarray summing to K, or -1.",
        "input_format": "Line 1: n K\nLine 2: n integers",
        "output_format": "l r or -1",
        "constraints": "1 <= n <= 200000, -10^14 <= K <= 10^14, -10^9 <= a[i] <= 10^9",
        "starter": "import sys\n",
        "sample_tests": [
            {"input_text": "5 12\n1 2 3 7 5\n", "expected_output": "2 4"},
            {"input_text": "3 100\n1 2 3\n", "expected_output": "-1"},
        ],
        "edge_case_inputs": [
            "1 0\n0\n",
            "1 5\n5\n",
            "1 5\n3\n",
            "2 -3\n-1 -2\n",
            "3 0\n1 -1 2\n",
            "3 3\n1 2 3\n",
            "4 10\n1 2 3 4\n",
            "4 0\n1 2 3 4\n",
            "5 -10\n-2 -3 -5 1 2\n",
            "5 12\n1 2 3 7 5\n",
        ],
        "reference_solution": SUBARRAY_REF,
        "brute_force_solution": SUBARRAY_BRUTE,
        "gen_small_source": SUBARRAY_GEN_SMALL,
        "gen_source": SUBARRAY_GEN_WORST,
        "validate_source": SUBARRAY_VALIDATE,
        "checker_kind": "custom",
        "custom_checker": custom_checker,
        "start_n": 128,
        "max_n": 20000,
        "target_tier": 1,
        "rubric": [
            {"id": "prefix", "description": "Maintains running prefix sums", "points": 4},
            {"id": "hashmap", "description": "Stores previously seen prefix sums in a hash map", "points": 4},
            {"id": "negatives", "description": "Handles negative numbers and the not-found case", "points": 2},
        ],
    }


def test_always_true_checker_fails_g8_and_triggers_repair():
    bad = _subarray_draft("def check(input_text, expected_text, output_text):\n    return True\n")
    model = FakeAuthorModel([bad, bad])  # repair still returns bad checker -> stays draft
    res = generate_and_verify("Subarray sum K", model)
    assert res["repair_attempted"] is True
    assert "G8" in res["repaired_from_gates"]
    assert res["gates"]["G8"]["passed"] is False
    assert res["verified"] is False


def test_subarray_custom_checker_passes_g8():
    good = _subarray_draft(SUBARRAY_CHECKER)
    model = FakeAuthorModel([good])
    res = generate_and_verify("Subarray sum K", model)
    g8 = res["gates"]["G8"]
    assert g8["passed"] is True, g8["detail"]
    assert g8["checked"] == settings.checker_strictness_count
    for gid in ("G1", "G2", "G3", "G4", "G7", "G8"):
        assert res["gates"][gid]["passed"] is True, res["gates"][gid]["detail"]
    if sandbox_mode() == "docker":
        assert res["verified"] is True, {k: v["detail"] for k, v in res["gates"].items() if not v["passed"]}


@pytest.mark.skipif(
    sandbox_mode() != "docker",
    reason="Docker-only verification sandbox check",
)
def test_verify_uses_docker_sandbox():
    d = _canned_draft()
    res = authoring.run_all_gates(
        reference_solution=d["reference_solution"],
        brute_force_solution=d["brute_force_solution"],
        gen_small_source=d["gen_small_source"],
        gen_source=d["gen_source"],
        validate_source=d["validate_source"],
        checker_kind="tokens",
        custom_checker=None,
        samples=d["sample_tests"],
        edge_cases=d["edge_case_inputs"],
        extra_tests=None,
        start_n=128,
        max_n=20000,
        rubric=d["rubric"],
    )
    assert res["sandbox"] == "docker"
    assert res["verified"] is True
