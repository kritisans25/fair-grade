"""Idempotent demo seed for Prompt 5 results dashboard (6 candidates + similarity pair + override).

Usage (from backend/):
    python -m app.seed_results_demo
"""
from __future__ import annotations

from datetime import timedelta

from sqlmodel import Session, select

from .config import settings
from .db import engine
from .models import (
    Assessment,
    AssessmentQuestion,
    Attempt,
    AuditLog,
    Draft,
    DraftRevision,
    Grade,
    GradeJob,
    IntegrityEvent,
    Invite,
    Question,
    Submission,
    User,
    utcnow,
)
from .seed import seed_database

DEMO_TITLE = "Demo Assessment (6 Candidates)"

# Distinct candidate solutions for Two Sum (non-reference so reference stripping never hides the copy pair)
TWO_SUM_SORT_TWO_PTR = """import sys


def solve_two_sum(values, goal):
    indexed = sorted((val, idx) for idx, val in enumerate(values))
    left = 0
    right = len(indexed) - 1
    while left < right:
        current = indexed[left][0] + indexed[right][0]
        if current == goal:
            return indexed[left][1], indexed[right][1]
        if current < goal:
            left += 1
        else:
            right -= 1
    return -1, -1


raw = sys.stdin.read().split()
count = int(raw[0])
goal = int(raw[1])
numbers = [int(tok) for tok in raw[2:2 + count]]
a, b = solve_two_sum(numbers, goal)
print(a, b)
"""

# Renamed + re-commented copy of TWO_SUM_SORT_TWO_PTR (different names/comments, identical sanitized AST)
TWO_SUM_SORT_TWO_PTR_COPY = """# Completely original implementation written from scratch!
import sys


def find_target_pair(arr, target_val):
    # Pair values with their original positions and sort
    pairs = sorted((num, pos) for pos, num in enumerate(arr))
    lo = 0
    hi = len(pairs) - 1
    while lo < hi:
        pair_sum = pairs[lo][0] + pairs[hi][0]
        if pair_sum == target_val:
            return pairs[lo][1], pairs[hi][1]
        if pair_sum < target_val:
            lo += 1
        else:
            hi -= 1
    return -1, -1


# Parse stdin
tokens = sys.stdin.read().split()
n_items = int(tokens[0])
wanted = int(tokens[1])
items = [int(piece) for piece in tokens[2:2 + n_items]]
first_idx, second_idx = find_target_pair(items, wanted)
print(first_idx, second_idx)
"""

TWO_SUM_HASH_CUSTOM = """import sys


def find_indices(nums, target):
    memo = {}
    for pos, value in enumerate(nums):
        need = target - value
        if need in memo:
            return f"{memo[need]} {pos}"
        memo[value] = pos
    return ""


buf = sys.stdin.read().split()
size = int(buf[0])
tgt = int(buf[1])
arr = list(map(int, buf[2:2 + size]))
print(find_indices(arr, tgt))
"""

TWO_SUM_BRUTE = """import sys

data = sys.stdin.read().split()
n = int(data[0])
target = int(data[1])
nums = list(map(int, data[2:2 + n]))

def brute(arr, goal):
    for i in range(len(arr)):
        for j in range(i + 1, len(arr)):
            if arr[i] + arr[j] == goal:
                return i, j
    return None

res = brute(nums, target)
if res is not None:
    print(res[0], res[1])
"""

TWO_SUM_PARTIAL = """import sys

data = sys.stdin.read().split()
n = int(data[0])
target = int(data[1])
nums = list(map(int, data[2:2 + n]))

for i in range(n):
    need = target - nums[i]
    if need in nums:
        print(i, nums.index(need))
        break
"""

DUP_SET = """import sys

tokens = sys.stdin.read().split()
n = int(tokens[0])
values = list(map(int, tokens[1:1 + n]))

def has_dup(items):
    visited = set()
    for val in items:
        if val in visited:
            return True
        visited.add(val)
    return False

print("true" if has_dup(values) else "false")
"""

DUP_SORT = """import sys

tokens = sys.stdin.read().split()
n = int(tokens[0])
values = sorted(map(int, tokens[1:1 + n]))

def check_adjacent(arr):
    for idx in range(1, len(arr)):
        if arr[idx] == arr[idx - 1]:
            return "true"
    return "false"

print(check_adjacent(values))
"""

DUP_BRUTE = """import sys

tokens = sys.stdin.read().split()
n = int(tokens[0])
values = list(map(int, tokens[1:1 + n]))

found = False
for i in range(n):
    for j in range(i + 1, n):
        if values[i] == values[j]:
            found = True
            break
    if found:
        break
print("true" if found else "false")
"""

DUP_COUNTER = """import sys
from collections import Counter

raw = sys.stdin.read().split()
total = int(raw[0])
items = [int(x) for x in raw[1:1 + total]]

freq = Counter(items)
if any(v > 1 for v in freq.values()):
    print("true")
else:
    print("false")
"""

DUP_DICT_INDEX = """import sys

line = sys.stdin.read().split()
m = int(line[0])
nums = list(map(int, line[1:1 + m]))

positions = {}
answer = "false"
idx = 0
while idx < m:
    cur = nums[idx]
    if cur in positions:
        answer = "true"
        break
    positions[cur] = idx
    idx += 1
print(answer)
"""

DUP_LEN_SET = """import sys

buf = sys.stdin.read().split()
k = int(buf[0])
seq = [int(tok) for tok in buf[1:1 + k]]

unique_items = set(seq)
if len(unique_items) < len(seq):
    result = "true"
else:
    result = "false"
print(result)
"""

TWO_SUM_WHILE_BRUTE = """import sys

raw = sys.stdin.read().split()
count = int(raw[0])
wanted = int(raw[1])
arr = [int(x) for x in raw[2:2 + count]]

left = 0
done = False
while left < count and not done:
    right = left + 1
    while right < count:
        if arr[left] + arr[right] == wanted:
            print(left, right)
            done = True
            break
        right += 1
    left += 1
"""


def _fake_result(problem_id: int, correctness: float, efficiency: float, logic: float, verdict: str, approach: str) -> dict:
    score = round(correctness + efficiency + logic, 1)
    return {
        "problem_id": problem_id,
        "score": score,
        "max_score": 10.0,
        "verdict": verdict,
        "breakdown": {
            "correctness": {"score": correctness, "max": 4.0, "detail": f"{int(correctness / 4 * 100)}% of tests pass."},
            "efficiency": {"score": efficiency, "max": 3.0, "detail": approach},
            "logic": {"score": logic, "max": 3.0, "detail": approach},
            "penalty": {"score": 0.0, "detail": "No deduction."},
        },
        "tests": [
            {"name": "test 1", "input": "4 9\\n2 7 11 15", "expected": "0 1", "got": "0 1", "error": None, "passed": correctness >= 2, "ms": 1.2}
        ],
        "fixed_tests": None,
        "fatal": None,
        "complexity": None,
        "target": "O(n log n)",
        "repair": {"needed": False, "attempted": False},
        "logic": {
            "available": True,
            "approach": approach,
            "summary": f"Demo graded result: {verdict}.",
            "criteria": [
                {"id": "c1", "description": "Approach and efficiency", "max": 10, "score": int(round(score)), "reason": approach}
            ],
        },
        "notes": [],
        "sandbox": "docker",
        "elapsed_s": 0.4,
    }


def seed_results_demo(session: Session) -> dict:
    seed_database(session)
    email = settings.demo_email.strip().lower()
    user = session.exec(select(User).where(User.email == email)).first()
    assert user is not None and user.id is not None

    existing = session.exec(
        select(Assessment).where(Assessment.owner_id == user.id, Assessment.title == DEMO_TITLE)
    ).first()
    if existing is not None:
        return {"created": False, "assessment_id": existing.id, "title": existing.title}

    q1 = session.exec(select(Question).where(Question.owner_id == user.id, Question.title == "Two Sum")).first()
    q2 = session.exec(select(Question).where(Question.owner_id == user.id, Question.title == "Contains Duplicate")).first()
    assert q1 is not None and q1.id is not None and q2 is not None and q2.id is not None

    now = utcnow()
    a = Assessment(
        owner_id=user.id,
        title=DEMO_TITLE,
        instructions="Solve both questions. Total marks: 100 (50 each).",
        duration_minutes=45,
        allowed_languages=["python"],
        show_score_to_candidate=True,
        total_marks=100.0,
        similarity_threshold=0.85,
        created_at=now - timedelta(days=1),
        updated_at=now - timedelta(hours=2),
    )
    session.add(a)
    session.flush()
    assert a.id is not None

    session.add(AssessmentQuestion(assessment_id=a.id, question_id=q1.id, order=0, points_weight=1.0))
    session.add(AssessmentQuestion(assessment_id=a.id, question_id=q2.id, order=1, points_weight=1.0))

    candidates = [
        {
            "name": "Aarav Mehta",
            "email": "aarav@example.com",
            "status": "submitted",
            "minutes": 18,
            "q1": (TWO_SUM_HASH_CUSTOM, _fake_result(q1.id, 4.0, 3.0, 3.0, "Correct and efficient", "Hash map, single pass")),
            "q2": (DUP_SET, _fake_result(q2.id, 4.0, 3.0, 3.0, "Correct and efficient", "Set lookup, early exit")),
            "events": [("tab_visible", None)],
        },
        {
            "name": "Maya Lin",
            "email": "maya@example.com",
            "status": "submitted",
            "minutes": 26,
            "q1": (TWO_SUM_SORT_TWO_PTR, _fake_result(q1.id, 4.0, 3.0, 2.5, "Correct and efficient", "Sorting with two pointers")),
            "q2": (DUP_SORT, _fake_result(q2.id, 4.0, 3.0, 2.5, "Correct and efficient", "Sort and scan adjacent")),
            "events": [],
        },
        {
            "name": "Devon Brooks",
            "email": "devon@example.com",
            "status": "submitted",
            "minutes": 14,
            "q1": (TWO_SUM_SORT_TWO_PTR_COPY, _fake_result(q1.id, 4.0, 3.0, 2.5, "Correct and efficient", "Sorting with two pointers")),
            "q2": (DUP_COUNTER, _fake_result(q2.id, 4.0, 3.0, 2.0, "Correct and efficient", "Counter frequency map")),
            "events": [("tab_hidden", None), ("tab_visible", None), ("paste", 412)],
        },
        {
            "name": "Priya Nair",
            "email": "priya@example.com",
            "status": "submitted",
            "minutes": 34,
            "q1": (TWO_SUM_BRUTE, _fake_result(q1.id, 4.0, 1.0, 1.5, "Correct, but brute force", "Nested loops")),
            "q2": (DUP_DICT_INDEX, _fake_result(q2.id, 4.0, 3.0, 2.5, "Correct and efficient", "Dictionary index check")),
            "events": [("window_blur", None)],
        },
        {
            "name": "Liam O'Connor",
            "email": "liam@example.com",
            "status": "expired",
            "minutes": 45,
            "q1": (TWO_SUM_PARTIAL, _fake_result(q1.id, 2.5, 1.0, 1.5, "Partially correct", "Linear membership scan; self-index bug")),
            "q2": (DUP_LEN_SET, _fake_result(q2.id, 4.0, 3.0, 2.0, "Correct and efficient", "Compare set length")),
            "events": [("tab_hidden", None), ("tab_visible", None)],
        },
        {
            "name": "Sofia Alvarez",
            "email": "sofia@example.com",
            "status": "submitted",
            "minutes": 29,
            "q1": (TWO_SUM_WHILE_BRUTE, _fake_result(q1.id, 4.0, 1.0, 2.0, "Correct, but brute force", "Nested while loops")),
            "q2": (DUP_BRUTE, _fake_result(q2.id, 4.0, 1.0, 1.0, "Correct, but brute force", "Nested loops")),
            "events": [],
        },
    ]

    override_target_sub_id: int | None = None
    override_target_att_id: int | None = None

    for idx, c in enumerate(candidates):
        started = now - timedelta(hours=6 - idx)
        deadline = started + timedelta(minutes=45)
        submitted = started + timedelta(minutes=c["minutes"])

        inv = Invite(assessment_id=a.id, email=c["email"], used_at=started, created_at=started - timedelta(hours=1))
        session.add(inv)
        session.flush()
        assert inv.id is not None

        att = Attempt(
            invite_id=inv.id,
            assessment_id=a.id,
            candidate_name=c["name"],
            started_at=started,
            deadline=deadline,
            submitted_at=submitted,
            status=c["status"],
        )
        session.add(att)
        session.flush()
        assert att.id is not None

        for q_obj, (code, result_json) in ((q1, c["q1"]), (q2, c["q2"])):
            assert q_obj.id is not None
            session.add(Draft(attempt_id=att.id, question_id=q_obj.id, language="python", code=code, updated_at=submitted))
            session.add(DraftRevision(attempt_id=att.id, question_id=q_obj.id, language="python", code=q_obj.starter, saved_at=started + timedelta(minutes=1)))
            session.add(DraftRevision(attempt_id=att.id, question_id=q_obj.id, language="python", code=code, saved_at=submitted - timedelta(seconds=20)))

            sub = Submission(
                attempt_id=att.id,
                question_id=q_obj.id,
                language="python",
                code=code,
                source="sweep" if c["status"] == "expired" else "manual",
                created_at=submitted,
            )
            session.add(sub)
            session.flush()
            assert sub.id is not None

            session.add(GradeJob(submission_id=sub.id, state="done", attempts=1, error=None, created_at=submitted, updated_at=submitted + timedelta(seconds=5)))
            session.add(Grade(submission_id=sub.id, result_json=result_json, score=float(result_json["score"]), created_at=submitted + timedelta(seconds=5)))

            if c["name"] == "Priya Nair" and q_obj.id == q1.id:
                override_target_sub_id = sub.id
                override_target_att_id = att.id

        for ev_idx, (ev_type, char_count) in enumerate(c["events"]):
            session.add(
                IntegrityEvent(
                    attempt_id=att.id,
                    event_type=ev_type,
                    char_count=char_count,
                    occurred_at=started + timedelta(minutes=2 + ev_idx),
                )
            )

    # Add one audited manual override on Priya Nair's Two Sum (32.5 -> 38.0 / 50)
    if override_target_sub_id is not None and override_target_att_id is not None:
        session.add(
            AuditLog(
                assessment_id=a.id,
                attempt_id=override_target_att_id,
                submission_id=override_target_sub_id,
                question_id=q1.id,
                actor_id=user.id,
                action="override",
                original_score=32.5,
                new_score=38.0,
                max_score=50.0,
                reason="Clear explanation of trade-offs during follow-up interview",
                created_at=now - timedelta(minutes=30),
            )
        )

    session.commit()
    return {"created": True, "assessment_id": a.id, "title": a.title}


def main() -> None:
    with Session(engine) as session:
        res = seed_results_demo(session)
    state = "created" if res["created"] else "already exists"
    print(f"Demo results assessment {state}: id={res['assessment_id']} title={res['title']!r}")


if __name__ == "__main__":
    main()
