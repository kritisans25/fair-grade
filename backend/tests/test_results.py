"""Tests for Prompt 5: results dashboard, weighted total marks, regrade history,
overrides + audit log, similarity filtering, CSV neutralization, and draft revisions.
"""
from __future__ import annotations

import csv
import io

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app import workers as workers_mod
from app.main import app
from app.models import (
    AuditLog,
    DraftRevision,
    Grade,
    GradeJob,
    Question,
    Submission,
    TestCase as DBTestCase,
    utcnow,
)
from app.similarity import find_similar_pairs
from tests.test_pipeline import FakeModel


def _signup_client(email: str, name: str) -> TestClient:
    client = TestClient(app)
    r = client.post("/api/auth/signup", json={"email": email, "name": name, "password": "password123"})
    assert r.status_code == 201
    return client


def _create_two_sum_question(db_session: Session, owner_id: int) -> Question:
    q = Question(
        owner_id=owner_id,
        title="Two Sum",
        difficulty="Easy",
        statement="Print indices i j such that nums[i] + nums[j] == target.",
        input_format="Line 1: n target\nLine 2: nums",
        output_format="i j",
        constraints="2 <= n <= 10^5",
        starter=(
            "import sys\n"
            "data = sys.stdin.read().split()\n"
            "n, target = int(data[0]), int(data[1])\n"
            "nums = list(map(int, data[2:2 + n]))\n"
        ),
        checker_kind="tokens",
        generator_source="def gen(n, rng):\n    return f'{n}\\n'\n",
        start_n=10,
        max_n=100,
        target_tier=2,
        rubric=[{"id": "lookup", "description": "Fast lookup", "points": 10}],
        reference_solution=(
            "import sys\n"
            "data = sys.stdin.read().split()\n"
            "n, target = int(data[0]), int(data[1])\n"
            "nums = list(map(int, data[2:2 + n]))\n"
            "seen = {}\n"
            "for i, x in enumerate(nums):\n"
            "    if target - x in seen:\n"
            "        print(seen[target - x], i)\n"
            "        break\n"
            "    seen[x] = i\n"
        ),
        reference_language="python",
        status="published",
    )
    db_session.add(q)
    db_session.flush()
    assert q.id is not None
    db_session.add(DBTestCase(question_id=q.id, input_text="4 9\n2 7 11 15\n", expected_output="0 1", is_sample=True, order=0))
    db_session.commit()
    db_session.refresh(q)
    return q


def _fake_result(score: float, max_score: float = 10.0) -> dict:
    return {
        "problem_id": 1,
        "score": score,
        "max_score": max_score,
        "verdict": "Demo verdict",
        "breakdown": {
            "correctness": {"score": min(4.0, score), "max": 4.0, "detail": "ok"},
            "efficiency": {"score": 3.0, "max": 3.0, "detail": "ok"},
            "logic": {"score": max(0.0, score - 7.0), "max": 3.0, "detail": "ok"},
            "penalty": {"score": 0.0, "detail": "No deduction."},
        },
        "tests": [],
        "fixed_tests": None,
        "fatal": None,
        "complexity": None,
        "target": "O(n log n)",
        "repair": {"needed": False, "attempted": False},
        "logic": {"available": True, "approach": "direct", "summary": "ok", "criteria": []},
        "notes": [],
        "sandbox": "local",
        "elapsed_s": 0.1,
    }


def _setup_weighted_assessment(db_session: Session):
    rec = _signup_client("rec@example.com", "Lead Recruiter")
    rec_id = rec.get("/api/auth/me").json()["id"]
    q1 = _create_two_sum_question(db_session, rec_id)
    q2 = _create_two_sum_question(db_session, rec_id)
    q2.title = "Contains Duplicate"
    db_session.add(q2)
    db_session.commit()

    resp = rec.post("/api/assessments", json={
        "title": "Weighted Screen",
        "instructions": "Test",
        "duration_minutes": 30,
        "allowed_languages": ["python"],
        "show_score_to_candidate": True,
        "total_marks": 100.0,
        "similarity_threshold": 0.85,
        "questions": [
            {"question_id": q1.id, "order": 0, "points_weight": 3.0},
            {"question_id": q2.id, "order": 1, "points_weight": 1.0},
        ],
    })
    assert resp.status_code == 201, resp.text
    assessment = resp.json()
    invites = rec.post(f"/api/assessments/{assessment['id']}/invites", json={
        "emails": ["c1@example.com", "c2@example.com"], "count": 0, "label_prefix": "C",
    }).json()
    return rec, assessment, [q1, q2], invites


def test_weighted_totals_out_of_total_marks_consistent_across_candidate_dashboard_csv(db_session):
    rec, assessment, [q1, q2], invites = _setup_weighted_assessment(db_session)
    tok = invites[0]["token"]
    cand = TestClient(app)
    assert cand.post(f"/api/t/{tok}/start", json={"candidate_name": "Alice"}).status_code == 201
    assert cand.post(f"/api/t/{tok}/questions/{q1.id}/submit", json={"language": "python", "code": "print(0, 1)\n"}).status_code == 202
    assert cand.post(f"/api/t/{tok}/questions/{q2.id}/submit", json={"language": "python", "code": "print('true')\n"}).status_code == 202
    assert cand.post(f"/api/t/{tok}/finish", json={}).status_code == 200

    subs = list(db_session.exec(select(Submission).order_by(Submission.question_id)).all())
    # q1 weight 3 -> 75 marks; raw 8/10 -> 60 / 75
    # q2 weight 1 -> 25 marks; raw 10/10 -> 25 / 25
    # total -> 85 / 100
    for sub, score in ((subs[0], 8.0), (subs[1], 10.0)):
        db_session.add(Grade(submission_id=sub.id, result_json=_fake_result(score), score=score, created_at=utcnow()))
        job = db_session.exec(select(GradeJob).where(GradeJob.submission_id == sub.id)).first()
        job.state = "done"
        db_session.add(job)
    db_session.commit()

    cand_summary = cand.get(f"/api/t/{tok}").json()["score_summary"]
    assert cand_summary["total_score"] == 85.0
    assert cand_summary["total_marks"] == 100.0
    assert cand_summary["questions"][0]["score"] == 60.0
    assert cand_summary["questions"][0]["max_marks"] == 75.0
    assert cand_summary["questions"][1]["score"] == 25.0
    assert cand_summary["questions"][1]["max_marks"] == 25.0

    results = rec.get(f"/api/assessments/{assessment['id']}/results").json()
    assert results["total_marks"] == 100.0
    assert results["rows"][0]["total_score"] == 85.0
    assert results["rows"][0]["question_scores"][0]["score"] == 60.0
    assert results["rows"][0]["question_scores"][1]["score"] == 25.0
    assert sum(b["count"] for b in results["histogram"]) == 1

    csv_resp = rec.get(f"/api/assessments/{assessment['id']}/results.csv")
    assert csv_resp.status_code == 200
    rows = list(csv.reader(io.StringIO(csv_resp.text)))
    assert "total_score (/100)" in rows[0]
    assert "Two Sum (/75)" in rows[0]
    assert "Contains Duplicate (/25)" in rows[0]
    assert "60" in rows[1] and "25" in rows[1] and "85" in rows[1]


def test_regrade_keeps_history_and_override_persists_until_removed(db_session, monkeypatch):
    rec, assessment, [q1, _q2], invites = _setup_weighted_assessment(db_session)
    other = _signup_client("other@example.com", "Other")
    tok = invites[0]["token"]
    cand = TestClient(app)
    assert cand.post(f"/api/t/{tok}/start", json={"candidate_name": "Grace"}).status_code == 201
    assert cand.post(f"/api/t/{tok}/questions/{q1.id}/submit", json={"language": "python", "code": "print(0, 1)\n"}).status_code == 202
    assert cand.post(f"/api/t/{tok}/finish", json={}).status_code == 200

    sub = db_session.exec(select(Submission)).first()
    job = db_session.exec(select(GradeJob)).first()
    assert sub is not None and job is not None

    # Initial grade: 5.0/10 -> 37.5/75
    monkeypatch.setattr(workers_mod, "grade", lambda *_a, **_kw: _fake_result(5.0))
    done1 = workers_mod.process_grade_job(job.id, model=FakeModel())
    assert done1 is not None and done1.state == "done"

    # Override requires non-empty reason
    bad_ov = rec.post(f"/api/submissions/{sub.id}/override", json={"new_score": 55.0, "reason": "   "})
    assert bad_ov.status_code == 400

    # Other recruiter gets 404 on override/regrade/results
    assert other.post(f"/api/submissions/{sub.id}/override", json={"new_score": 55.0, "reason": "x"}).status_code == 404
    assert other.post(f"/api/submissions/{sub.id}/regrade", json={"reason": "x"}).status_code == 404
    assert other.get(f"/api/assessments/{assessment['id']}/results").status_code == 404
    assert other.get(f"/api/assessments/{assessment['id']}/results.csv").status_code == 404

    # Apply override: 55.0 / 75 (original Grade row stays untouched)
    ov = rec.post(f"/api/submissions/{sub.id}/override", json={"new_score": 55.0, "reason": "Great approach"})
    assert ov.status_code == 200
    assert ov.json()["original_score"] == 37.5
    assert ov.json()["new_score"] == 55.0

    # Regrade after override -> new Grade row = 9.0/10 (67.5/75), but override STAYS effective (55.0)
    regraded = rec.post(f"/api/submissions/{sub.id}/regrade", json={"reason": "Updated test suite"})
    assert regraded.status_code == 200 and regraded.json()["state"] == "queued"

    monkeypatch.setattr(workers_mod, "grade", lambda *_a, **_kw: _fake_result(9.0))
    done2 = workers_mod.process_grade_job(job.id, model=FakeModel())
    assert done2 is not None and done2.state == "done"

    grades_in_db = list(db_session.exec(select(Grade).where(Grade.submission_id == sub.id).order_by(Grade.id)).all())
    assert len(grades_in_db) == 2
    assert grades_in_db[0].score == 5.0
    assert grades_in_db[1].score == 9.0

    attempt_id = sub.attempt_id
    det = rec.get(f"/api/assessments/{assessment['id']}/attempts/{attempt_id}").json()
    q1_det = det["questions"][0]
    assert q1_det["overridden"] is True
    assert q1_det["effective_score"] == 55.0
    assert q1_det["latest_auto_score"] == 67.5
    assert len(q1_det["grade_history"]) == 2
    assert q1_det["grade_history"][0]["is_current"] is True
    assert q1_det["grade_history"][1]["is_current"] is False

    # Removing override requires reason, is audited, and restores latest auto-grade (67.5)
    assert rec.delete(f"/api/submissions/{sub.id}/override?reason=   ").status_code == 400
    removed = rec.delete(f"/api/submissions/{sub.id}/override?reason=Regrade+is+accurate")
    assert removed.status_code == 200
    assert removed.json()["action"] == "override_removed"

    det_after = rec.get(f"/api/assessments/{assessment['id']}/attempts/{attempt_id}").json()
    assert det_after["questions"][0]["overridden"] is False
    assert det_after["questions"][0]["effective_score"] == 67.5

    audits = list(db_session.exec(select(AuditLog).where(AuditLog.submission_id == sub.id)).all())
    assert {a.action for a in audits} == {"override", "regrade", "override_removed"}


def test_similarity_flags_renamed_copy_but_not_independent_optimal_solutions():
    starter = (
        "import sys\n"
        "data = sys.stdin.read().split()\n"
        "n, target = int(data[0]), int(data[1])\n"
        "nums = list(map(int, data[2:2 + n]))\n"
    )
    reference = starter + (
        "seen = {}\n"
        "for i, x in enumerate(nums):\n"
        "    if target - x in seen:\n"
        "        print(seen[target - x], i)\n"
        "        break\n"
        "    seen[x] = i\n"
    )

    # Independent optimal #1: sort + two pointers helper
    sort_two_ptr_a = """import sys
def solve_pair(values, goal):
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
a, b = solve_pair(numbers, goal)
print(a, b)
"""

    # Renamed + re-commented copy of sort_two_ptr_a (MUST be flagged)
    sort_two_ptr_copy = """# Totally independent work
import sys
def locate_sum(arr, wanted):
    # sort with original indices
    entries = sorted((num, pos) for pos, num in enumerate(arr))
    lo = 0
    hi = len(entries) - 1
    while lo < hi:
        total = entries[lo][0] + entries[hi][0]
        if total == wanted:
            return entries[lo][1], entries[hi][1]
        if total < wanted:
            lo += 1
        else:
            hi -= 1
    return -1, -1
tokens = sys.stdin.read().split()
sz = int(tokens[0])
tgt = int(tokens[1])
items = [int(p) for p in tokens[2:2 + sz]]
first, second = locate_sum(items, tgt)
print(first, second)
"""

    # Independent optimal #2: dict-based two-pass lookup helper
    hash_two_pass = """import sys
def build_lookup(seq):
    table = {}
    for pos in range(len(seq)):
        val = seq[pos]
        if val not in table:
            table[val] = []
        table[val].append(pos)
    return table

def find_pair(seq, needed):
    lookup = build_lookup(seq)
    for pos, val in enumerate(seq):
        comp = needed - val
        if comp in lookup:
            for other in lookup[comp]:
                if other != pos:
                    return pos, other
    return None

parts = sys.stdin.read().split()
length = int(parts[0])
goal_sum = int(parts[1])
elems = list(map(int, parts[2:2 + length]))
ans = find_pair(elems, goal_sum)
if ans is not None:
    print(ans[0], ans[1])
"""

    # Short submission (< 40 tokens after sanitizing) MUST be skipped
    tiny = "print('0 1')\n"

    subs = [
        {"submission_id": 1, "attempt_id": 1, "candidate_name": "Sort A", "question_id": 1, "question_title": "Two Sum", "code": sort_two_ptr_a},
        {"submission_id": 2, "attempt_id": 2, "candidate_name": "Sort Copy", "question_id": 1, "question_title": "Two Sum", "code": sort_two_ptr_copy},
        {"submission_id": 3, "attempt_id": 3, "candidate_name": "Hash Two Pass", "question_id": 1, "question_title": "Two Sum", "code": hash_two_pass},
        {"submission_id": 4, "attempt_id": 4, "candidate_name": "Tiny", "question_id": 1, "question_title": "Two Sum", "code": tiny},
    ]

    pairs = find_similar_pairs(subs, starter_code=starter, reference_code=reference, threshold=0.85)
    assert len(pairs) == 1
    assert {pairs[0]["candidate_a_name"], pairs[0]["candidate_b_name"]} == {"Sort A", "Sort Copy"}
    assert pairs[0]["similarity"] >= 0.85
    assert pairs[0]["label"] == "similar code"


def test_csv_neutralizes_formula_injection(db_session):
    rec, assessment, _qs, invites = _setup_weighted_assessment(db_session)
    cand = TestClient(app)
    assert cand.post(f"/api/t/{invites[0]['token']}/start", json={"candidate_name": "=cmd|' /C calc'!A0"}).status_code == 201
    assert cand.post(f"/api/t/{invites[1]['token']}/start", json={"candidate_name": "+SUM(1,2)"}).status_code == 201

    resp = rec.get(f"/api/assessments/{assessment['id']}/results.csv")
    assert resp.status_code == 200
    rows = list(csv.reader(io.StringIO(resp.text)))
    names = {row[0] for row in rows[1:]}
    assert "'=cmd|' /C calc'!A0" in names
    assert "'+SUM(1,2)" in names


def test_draft_revisions_dedupe_and_cap_at_100(db_session):
    _rec, _assessment, [q1, _q2], invites = _setup_weighted_assessment(db_session)
    tok = invites[0]["token"]
    cand = TestClient(app)
    assert cand.post(f"/api/t/{tok}/start", json={"candidate_name": "Reviser"}).status_code == 201

    # Saving the same code 3 times creates only 1 revision
    for _ in range(3):
        assert cand.put(f"/api/t/{tok}/drafts/{q1.id}", json={"language": "python", "code": "x = 0\n"}).status_code == 200
    revs = list(db_session.exec(select(DraftRevision)).all())
    assert len(revs) == 1

    # Saving 105 distinct revisions caps stored rows at 100 (keeping the newest)
    for i in range(1, 106):
        assert cand.put(f"/api/t/{tok}/drafts/{q1.id}", json={"language": "python", "code": f"x = {i}\n"}).status_code == 200

    revs_after = list(db_session.exec(select(DraftRevision).order_by(DraftRevision.id)).all())
    assert len(revs_after) == 100
    assert revs_after[0].code == "x = 6\n"
    assert revs_after[-1].code == "x = 105\n"
