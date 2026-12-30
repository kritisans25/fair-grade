"""Tests for timed assessments, invites, candidate flows, sweep, and grading queue."""
from __future__ import annotations

import base64
import threading
from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlmodel import Session, select

from app import assessments as assess_mod
from app import workers as workers_mod
from app.db import engine
from app.grader import llm as llm_mod
from app.grader.sandbox import SandboxError
from app.main import app
from app.models import (
    Attempt,
    Grade,
    GradeJob,
    IntegrityEvent,
    Question,
    Submission,
    TestCase as DBTestCase,
    as_utc,
    utcnow,
)
from tests.test_pipeline import FakeModel


def _signup_client(email: str = "recruiter@example.com", name: str = "Recruiter") -> TestClient:
    client = TestClient(app)
    r = client.post("/api/auth/signup", json={
        "email": email, "name": name, "password": "password123",
    })
    assert r.status_code == 201
    return client


def _create_question(
    db_session: Session,
    owner_id: int,
    title: str = "Double It",
    status: str = "published",
    hidden_input: str = "999\n",
    hidden_expected: str = "1998",
) -> Question:
    q = Question(
        owner_id=owner_id,
        title=title,
        difficulty="Easy",
        statement="Read integer n and print 2*n.",
        input_format="One integer n",
        output_format="One integer 2*n",
        constraints="1 <= n <= 10000",
        starter="n = int(input())\nprint(n * 2)\n",
        checker_kind="tokens",
        generator_source="def gen(n, rng):\n    return f'{n}\\n'\n",
        start_n=10,
        max_n=100,
        target_tier=0,
        rubric=[{"id": "double_secret_rubric", "description": "SECRET_RUBRIC_TEXT", "points": 10}],
        reference_solution="print(int(input()) * 2)\n",
        reference_language="python",
        status=status,
    )
    db_session.add(q)
    db_session.flush()
    assert q.id is not None
    db_session.add(
        DBTestCase(question_id=q.id, input_text="3\n", expected_output="6", is_sample=True, order=0)
    )
    db_session.add(
        DBTestCase(
            question_id=q.id,
            input_text=hidden_input,
            expected_output=hidden_expected,
            is_sample=False,
            order=1,
        )
    )
    db_session.commit()
    db_session.refresh(q)
    return q


def _setup_two_question_assessment(
    db_session: Session,
    *,
    duration_minutes: int = 30,
    closes_at=None,
    show_score_to_candidate: bool = False,
):
    client = _signup_client()
    me = client.get("/api/auth/me").json()
    q1 = _create_question(db_session, me["id"], title="Q1 Double", hidden_input="777\n", hidden_expected="1554")
    q2 = _create_question(db_session, me["id"], title="Q2 Double", hidden_input="888\n", hidden_expected="1776")
    payload = {
        "title": "Backend Screening",
        "instructions": "Solve both questions carefully.",
        "duration_minutes": duration_minutes,
        "allowed_languages": ["python"],
        "show_score_to_candidate": show_score_to_candidate,
        "questions": [
            {"question_id": q1.id, "order": 0, "points_weight": 2.0},
            {"question_id": q2.id, "order": 1, "points_weight": 1.0},
        ],
    }
    if closes_at is not None:
        payload["closes_at"] = closes_at.isoformat()
    r = client.post("/api/assessments", json=payload)
    assert r.status_code == 201, r.text
    assessment = r.json()
    inv_r = client.post(
        f"/api/assessments/{assessment['id']}/invites",
        json={"emails": ["alice@example.com"], "count": 2, "label_prefix": "Link"},
    )
    assert inv_r.status_code == 201
    invites = inv_r.json()
    return client, assessment, [q1, q2], invites


def _stub_grade_ok(score: float = 9.0, max_score: float = 10.0):
    return {
        "problem_id": 1,
        "score": score,
        "max_score": max_score,
        "verdict": "Correct and efficient",
        "breakdown": {
            "correctness": {"score": 4.0, "max": 4.0, "detail": "100% of tests pass."},
            "efficiency": {"score": 3.0, "max": 3.0, "detail": "Fast."},
            "logic": {"score": 2.0, "max": 3.0, "detail": "Clean approach."},
            "penalty": {"score": 0.0, "detail": "No deduction."},
        },
        "tests": [{"name": "hidden", "input": "SECRET_HIDDEN_IN", "expected": "SECRET_HIDDEN_OUT", "passed": True}],
        "fatal": None,
        "repair": {"needed": False, "attempted": False},
        "logic": {
            "available": True,
            "criteria": [{"id": "c1", "description": "SECRET_RUBRIC_TEXT", "max": 10, "score": 8, "reason": "ok"}],
            "approach": "direct",
            "summary": "Good",
            "sanitized_code": "print(int(input())*2)",
        },
        "notes": [],
        "sandbox": "local",
        "elapsed_s": 0.1,
    }


class AlwaysFailModel:
    def __init__(self, exc: Exception | None = None):
        self.exc = exc or llm_mod.LLMError("LLM timeout")
        self.calls = 0

    def complete_json(self, system, user):
        self.calls += 1
        raise self.exc


class FailThenSucceedModel(FakeModel):
    def __init__(self, fail_times: int):
        super().__init__()
        self.fail_times = fail_times
        self.calls = 0

    def complete_json(self, system, user):
        self.calls += 1
        if self.calls <= self.fail_times:
            raise llm_mod.LLMError("transient 502")
        return super().complete_json(system, user)


def test_assessment_crud_invites_and_cross_recruiter_404(db_session):
    alice = _signup_client("alice@example.com", "Alice")
    bob = _signup_client("bob@example.com", "Bob")
    alice_id = alice.get("/api/auth/me").json()["id"]

    draft_q = _create_question(db_session, alice_id, title="Draft Q", status="draft")
    pub_q = _create_question(db_session, alice_id, title="Published Q", status="published")

    # Draft questions cannot be added
    bad = alice.post("/api/assessments", json={
        "title": "Bad", "duration_minutes": 10,
        "questions": [{"question_id": draft_q.id, "order": 0, "points_weight": 1.0}],
    })
    assert bad.status_code == 400

    # Unsupported language rejected
    bad_lang = alice.post("/api/assessments", json={
        "title": "Bad Lang", "duration_minutes": 10, "allowed_languages": ["cobol"],
    })
    assert bad_lang.status_code == 400

    created = alice.post("/api/assessments", json={
        "title": "Spring Assessment",
        "instructions": "Good luck.",
        "duration_minutes": 45,
        "allowed_languages": ["python"],
        "show_score_to_candidate": False,
        "questions": [{"question_id": pub_q.id, "order": 0, "points_weight": 5.0}],
    })
    assert created.status_code == 201
    aid = created.json()["id"]

    # Update title and add invites
    upd = alice.patch(f"/api/assessments/{aid}", json={"title": "Spring Assessment v2"})
    assert upd.status_code == 200 and upd.json()["title"] == "Spring Assessment v2"

    inv_resp = alice.post(f"/api/assessments/{aid}/invites", json={
        "emails": ["c1@example.com", "c2@example.com"],
        "count": 2,
        "label_prefix": "Batch",
    })
    assert inv_resp.status_code == 201
    invites = inv_resp.json()
    assert len(invites) == 4
    tokens = [i["token"] for i in invites]
    assert len(set(tokens)) == 4
    for tok in tokens:
        raw_bytes = base64.urlsafe_b64decode(tok + "=" * (-len(tok) % 4))
        assert len(raw_bytes) >= 16  # >= 128 bits entropy

    # Bob gets 404 on Alice's assessment and invites
    assert bob.get("/api/assessments").json() == []
    assert bob.get(f"/api/assessments/{aid}").status_code == 404
    assert bob.patch(f"/api/assessments/{aid}", json={"title": "Nope"}).status_code == 404
    assert bob.post(f"/api/assessments/{aid}/close").status_code == 404
    assert bob.post(f"/api/assessments/{aid}/invites", json={"count": 1}).status_code == 404


def test_token_flow_second_start_refused_and_no_secret_leaks(db_session):
    closes_soon = utcnow() + timedelta(minutes=10)
    _recruiter, _assessment, questions, invites = _setup_two_question_assessment(
        db_session, duration_minutes=60, closes_at=closes_soon, show_score_to_candidate=False,
    )
    tok = invites[0]["token"]
    cand = TestClient(app)

    pre = cand.get(f"/api/t/{tok}")
    assert pre.status_code == 200
    assert pre.json()["availability"] == "open"
    assert pre.json()["questions"] == []

    started = cand.post(f"/api/t/{tok}/start", json={"candidate_name": "Ada Lovelace"})
    assert started.status_code == 201
    body = started.json()
    assert body["availability"] == "used"
    # Deadline clamped to closes_at (10 min) rather than duration (60 min)
    deadline_str = body["attempt"]["deadline"].replace("Z", "+00:00")
    deadline = as_utc(assess_mod.datetime.fromisoformat(deadline_str))
    assert deadline is not None
    assert abs((deadline - closes_soon).total_seconds()) < 2

    # Ensure hidden tests, expected outputs, rubrics, and reference solution are NEVER exposed
    raw_text = started.text
    for secret in ("777", "1554", "888", "1776", "SECRET_RUBRIC_TEXT", "reference_solution", "rubric"):
        assert secret not in raw_text
    assert body["score_summary"] is None
    assert len(body["questions"]) == 2
    assert len(body["questions"][0]["sample_tests"]) == 1

    # Second start with same token refused
    second = cand.post(f"/api/t/{tok}/start", json={"candidate_name": "Imp Poster"})
    assert second.status_code == 409

    # Save draft updates question status to draft
    q1_id = questions[0].id
    d = cand.put(f"/api/t/{tok}/drafts/{q1_id}", json={"language": "python", "code": "print(int(input())*2)\n"})
    assert d.status_code == 200
    after = cand.get(f"/api/t/{tok}").json()
    q1_state = next(q for q in after["questions"] if q["id"] == q1_id)
    assert q1_state["status"] == "draft"


def test_close_early_blocks_new_starts_but_keeps_active_deadlines(db_session):
    recruiter, assessment, questions, invites = _setup_two_question_assessment(
        db_session, duration_minutes=30,
    )
    tok_a = invites[0]["token"]
    tok_b = invites[1]["token"]
    cand = TestClient(app)

    start_a = cand.post(f"/api/t/{tok_a}/start", json={"candidate_name": "Alice"})
    assert start_a.status_code == 201
    deadline_before = start_a.json()["attempt"]["deadline"]

    closed = recruiter.post(f"/api/assessments/{assessment['id']}/close")
    assert closed.status_code == 200
    assert closed.json()["closes_at"] is not None

    # New attempt cannot start
    start_b = cand.post(f"/api/t/{tok_b}/start", json={"candidate_name": "Bob"})
    assert start_b.status_code == 403

    # Active attempt keeps its original full deadline and can still save drafts
    view_a = cand.get(f"/api/t/{tok_a}").json()
    assert view_a["attempt"]["deadline"] == deadline_before
    save = cand.put(f"/api/t/{tok_a}/drafts/{questions[0].id}", json={"language": "python", "code": "print(1)\n"})
    assert save.status_code == 200


def test_question_locked_after_submit(db_session):
    _recruiter, _assessment, questions, invites = _setup_two_question_assessment(db_session)
    tok = invites[0]["token"]
    q1_id, q2_id = questions[0].id, questions[1].id
    cand = TestClient(app)
    assert cand.post(f"/api/t/{tok}/start", json={"candidate_name": "Lock Test"}).status_code == 201

    sub = cand.post(f"/api/t/{tok}/questions/{q1_id}/submit", json={"language": "python", "code": "print(int(input())*2)\n"})
    assert sub.status_code == 202
    assert sub.json()["job_state"] == "queued"

    # Q1 is locked: draft, run-samples, and second submit all return 409
    assert cand.put(f"/api/t/{tok}/drafts/{q1_id}", json={"language": "python", "code": "print(0)\n"}).status_code == 409
    assert cand.post(f"/api/t/{tok}/questions/{q1_id}/run-samples", json={"language": "python", "code": "print(0)\n"}).status_code == 409
    assert cand.post(f"/api/t/{tok}/questions/{q1_id}/submit", json={"language": "python", "code": "print(0)\n"}).status_code == 409

    # Q2 remains unlocked
    assert cand.put(f"/api/t/{tok}/drafts/{q2_id}", json={"language": "python", "code": "print(int(input())*2)\n"}).status_code == 200


def test_finish_test_submits_unsubmitted_drafts(db_session):
    _recruiter, _assessment, questions, invites = _setup_two_question_assessment(db_session)
    tok = invites[0]["token"]
    q1_id, q2_id = questions[0].id, questions[1].id
    cand = TestClient(app)
    assert cand.post(f"/api/t/{tok}/start", json={"candidate_name": "Finisher"}).status_code == 201

    # Submit Q1 manually, save draft for Q2
    assert cand.post(f"/api/t/{tok}/questions/{q1_id}/submit", json={"language": "python", "code": "print(1)\n"}).status_code == 202
    assert cand.put(f"/api/t/{tok}/drafts/{q2_id}", json={"language": "python", "code": "print(2)\n"}).status_code == 200

    fin = cand.post(f"/api/t/{tok}/finish", json={})
    assert fin.status_code == 200
    assert fin.json()["status"] == "submitted"
    assert fin.json()["queued_submissions"] == 1

    # Verify DB holds 1 manual submission for Q1 and 1 finish submission for Q2
    subs = list(db_session.exec(select(Submission).order_by(Submission.question_id)).all())
    assert len(subs) == 2
    assert (subs[0].question_id, subs[0].source, subs[0].code) == (q1_id, "manual", "print(1)\n")
    assert (subs[1].question_id, subs[1].source, subs[1].code) == (q2_id, "finish", "print(2)\n")
    jobs = list(db_session.exec(select(GradeJob)).all())
    assert len(jobs) == 2 and all(j.state == "queued" for j in jobs)

    # Finishing again refused
    assert cand.post(f"/api/t/{tok}/finish", json={}).status_code == 409


def test_writes_after_deadline_refused(db_session):
    _recruiter, _assessment, questions, invites = _setup_two_question_assessment(db_session, duration_minutes=5)
    tok = invites[0]["token"]
    q1_id = questions[0].id
    cand = TestClient(app)
    assert cand.post(f"/api/t/{tok}/start", json={"candidate_name": "Late"}).status_code == 201

    att = db_session.exec(select(Attempt)).first()
    assert att is not None
    att.deadline = utcnow() - timedelta(seconds=10)
    db_session.add(att)
    db_session.commit()

    assert cand.put(f"/api/t/{tok}/drafts/{q1_id}", json={"language": "python", "code": "print(1)\n"}).status_code == 403
    assert cand.post(f"/api/t/{tok}/questions/{q1_id}/run-samples", json={"language": "python", "code": "print(1)\n"}).status_code == 403
    assert cand.post(f"/api/t/{tok}/questions/{q1_id}/submit", json={"language": "python", "code": "print(1)\n"}).status_code == 403
    assert cand.post(f"/api/t/{tok}/finish", json={}).status_code == 403
    assert cand.post(f"/api/t/{tok}/integrity", json={"event_type": "tab_hidden"}).status_code == 403


def test_sweep_submits_latest_drafts_for_expired_attempts(db_session):
    _recruiter, _assessment, questions, invites = _setup_two_question_assessment(db_session, duration_minutes=5)
    tok = invites[0]["token"]
    q1_id, q2_id = questions[0].id, questions[1].id
    cand = TestClient(app)
    assert cand.post(f"/api/t/{tok}/start", json={"candidate_name": "Timed Out"}).status_code == 201

    # Submit Q1 manually; save two drafts for Q2 (sweep must submit the latest)
    assert cand.post(f"/api/t/{tok}/questions/{q1_id}/submit", json={"language": "python", "code": "print(1)\n"}).status_code == 202
    assert cand.put(f"/api/t/{tok}/drafts/{q2_id}", json={"language": "python", "code": "print('old')\n"}).status_code == 200
    assert cand.put(f"/api/t/{tok}/drafts/{q2_id}", json={"language": "python", "code": "print('latest')\n"}).status_code == 200

    att = db_session.exec(select(Attempt)).first()
    assert att is not None
    att.deadline = utcnow() - timedelta(seconds=5)
    db_session.add(att)
    db_session.commit()

    swept = workers_mod.sweep_expired_attempts()
    assert swept == 1
    assert workers_mod.sweep_expired_attempts() == 0  # idempotent

    db_session.expire_all()
    att = db_session.get(Attempt, att.id)
    assert att is not None and att.status == "expired" and att.submitted_at is not None

    subs = list(db_session.exec(select(Submission).order_by(Submission.question_id)).all())
    assert len(subs) == 2
    assert (subs[0].question_id, subs[0].source, subs[0].code) == (q1_id, "manual", "print(1)\n")
    assert (subs[1].question_id, subs[1].source, subs[1].code) == (q2_id, "sweep", "print('latest')\n")
    jobs = list(db_session.exec(select(GradeJob)).all())
    assert len(jobs) == 2 and all(j.state == "queued" for j in jobs)


def test_cross_attempt_isolation_and_invalid_question(db_session):
    recruiter, _assessment, questions, invites = _setup_two_question_assessment(db_session)
    alice_id = recruiter.get("/api/auth/me").json()["id"]
    other_q = _create_question(db_session, alice_id, title="Unrelated Q")

    tok_a, tok_b = invites[0]["token"], invites[1]["token"]
    cand = TestClient(app)
    assert cand.post(f"/api/t/{tok_a}/start", json={"candidate_name": "Candidate A"}).status_code == 201
    assert cand.post(f"/api/t/{tok_b}/start", json={"candidate_name": "Candidate B"}).status_code == 201

    assert cand.put(f"/api/t/{tok_a}/drafts/{questions[0].id}", json={"language": "python", "code": "A_SECRET_CODE\n"}).status_code == 200
    view_b = cand.get(f"/api/t/{tok_b}")
    assert view_b.status_code == 200
    assert "A_SECRET_CODE" not in view_b.text
    assert view_b.json()["attempt"]["candidate_name"] == "Candidate B"

    # Cannot draft or submit a question outside the assessment
    assert cand.put(f"/api/t/{tok_a}/drafts/{other_q.id}", json={"language": "python", "code": "print(1)\n"}).status_code == 404
    assert cand.post(f"/api/t/{tok_a}/questions/{other_q.id}/submit", json={"language": "python", "code": "print(1)\n"}).status_code == 404


def test_run_samples_excludes_hidden_tests_and_rate_limits(db_session, monkeypatch):
    assess_mod.reset_sample_rate_limits()
    _recruiter, _assessment, questions, invites = _setup_two_question_assessment(db_session)
    tok = invites[0]["token"]
    q1_id = questions[0].id
    cand = TestClient(app)
    assert cand.post(f"/api/t/{tok}/start", json={"candidate_name": "Runner"}).status_code == 201

    seen_jobs: list[dict] = []

    def fake_run_harness(code: str, job: dict) -> dict:
        seen_jobs.append(job)
        return {
            "tests": [{"name": "sample 1", "input": "3", "expected": "6", "passed": True, "got": "6", "error": None, "ms": 1.2}],
            "fatal": None,
            "growth": None,
            "sandbox": "local",
        }

    monkeypatch.setattr(assess_mod, "run_harness", fake_run_harness)

    for i in range(10):
        resp = cand.post(f"/api/t/{tok}/questions/{q1_id}/run-samples", json={
            "language": "python", "code": "print(int(input())*2)\n",
        })
        assert resp.status_code == 200, resp.text
        assert "777" not in resp.text and "1554" not in resp.text
        assert resp.json()["remaining_runs_in_window"] == 9 - i

    # Verify ONLY sample test entered the harness job and growth is disabled
    assert len(seen_jobs) == 10
    assert len(seen_jobs[0]["tests"]) == 1
    assert seen_jobs[0]["tests"][0]["input"] == "3\n"
    assert seen_jobs[0]["growth_min_pass_ratio"] > 1.0
    assert "reference_code" not in seen_jobs[0]

    # 11th run within 1 minute hits rate limit
    over = cand.post(f"/api/t/{tok}/questions/{q1_id}/run-samples", json={
        "language": "python", "code": "print(int(input())*2)\n",
    })
    assert over.status_code == 429
    assert "retry-after" in {k.lower() for k in over.headers}


def test_grade_queue_with_fake_model_and_show_score_breakdown(db_session):
    _recruiter, _assessment, questions, invites = _setup_two_question_assessment(
        db_session, show_score_to_candidate=True,
    )
    tok = invites[0]["token"]
    q1_id = questions[0].id
    cand = TestClient(app)
    assert cand.post(f"/api/t/{tok}/start", json={"candidate_name": "Graded"}).status_code == 201
    assert cand.post(f"/api/t/{tok}/questions/{q1_id}/submit", json={
        "language": "python", "code": "print(int(input())*2)\n",
    }).status_code == 202

    # Score is hidden while attempt is still in progress
    assert cand.get(f"/api/t/{tok}").json()["score_summary"] is None

    assert cand.post(f"/api/t/{tok}/finish", json={}).status_code == 200

    job = db_session.exec(select(GradeJob)).first()
    assert job is not None and job.id is not None and job.state == "queued"

    done_job = workers_mod.process_grade_job(job.id, model=FakeModel())
    assert done_job is not None and done_job.state == "done" and done_job.attempts == 1

    grade_row = db_session.exec(select(Grade)).first()
    assert grade_row is not None and grade_row.score > 0

    after = cand.get(f"/api/t/{tok}")
    assert after.status_code == 200
    summary = after.json()["score_summary"]
    assert summary is not None and summary["grading_complete"] is True
    assert summary["total_marks"] == 100.0
    assert summary["questions"][0]["max_marks"] == 66.67
    assert summary["questions"][0]["score"] == round((grade_row.score / 10.0) * 66.67, 2)
    assert summary["questions"][0]["breakdown"] is not None
    # Hidden tests and rubric criteria text still never leak (inspect question payloads, not timestamps)
    for q_payload in after.json()["questions"]:
        q_dump = str(q_payload["sample_tests"])
        assert "777" not in q_dump and "1554" not in q_dump
    assert "SECRET_RUBRIC_TEXT" not in after.text
    assert "1554" not in str(after.json()["score_summary"])


def test_missing_llm_key_does_not_retry(db_session):
    _recruiter, _assessment, questions, invites = _setup_two_question_assessment(db_session)
    tok = invites[0]["token"]
    cand = TestClient(app)
    assert cand.post(f"/api/t/{tok}/start", json={"candidate_name": "No Key"}).status_code == 201
    assert cand.post(f"/api/t/{tok}/questions/{questions[0].id}/submit", json={
        "language": "python", "code": "print(int(input())*2)\n",
    }).status_code == 202

    job = db_session.exec(select(GradeJob)).first()
    assert job is not None and job.id is not None
    res = workers_mod.process_grade_job(job.id, model=None, use_default_model=False)
    assert res is not None and res.state == "done" and res.attempts == 1 and res.error is None
    assert db_session.exec(select(Grade)).first() is not None


def test_failing_job_retries_twice_then_fails_and_recruiter_retries(db_session, monkeypatch):
    recruiter, _assessment, questions, invites = _setup_two_question_assessment(db_session)
    other_recruiter = _signup_client("other@example.com", "Other")
    tok = invites[0]["token"]
    cand = TestClient(app)
    assert cand.post(f"/api/t/{tok}/start", json={"candidate_name": "Retry Cand"}).status_code == 201
    assert cand.post(f"/api/t/{tok}/questions/{questions[0].id}/submit", json={
        "language": "python", "code": "print(int(input())*2)\n",
    }).status_code == 202

    job = db_session.exec(select(GradeJob)).first()
    assert job is not None and job.id is not None

    # 1) LLM error when a model IS configured -> retries twice then fails
    bad_model = AlwaysFailModel(llm_mod.LLMError("OpenAI 503"))
    j1 = workers_mod.process_grade_job(job.id, model=bad_model)
    assert j1 is not None and j1.state == "queued" and j1.attempts == 1 and j1.error
    j2 = workers_mod.process_grade_job(job.id, model=bad_model)
    assert j2 is not None and j2.state == "queued" and j2.attempts == 2
    j3 = workers_mod.process_grade_job(job.id, model=bad_model)
    assert j3 is not None and j3.state == "failed" and j3.attempts == 3
    assert "503" in (j3.error or "")

    # Another recruiter cannot retry it (404)
    assert other_recruiter.post(f"/api/grade-jobs/{job.id}/retry").status_code == 404

    # Owner retries -> resets to queued, attempts=0; succeeds with FakeModel
    retried = recruiter.post(f"/api/grade-jobs/{job.id}/retry")
    assert retried.status_code == 200
    assert retried.json()["state"] == "queued" and retried.json()["attempts"] == 0

    # Retrying a non-failed job is rejected
    assert recruiter.post(f"/api/grade-jobs/{job.id}/retry").status_code == 409

    # Verify SandboxError also retries twice then fails
    def boom_grade(*_args, **_kwargs):
        raise SandboxError("Docker crashed")

    monkeypatch.setattr(workers_mod, "grade", boom_grade)
    for expected_state, expected_attempts in (("queued", 1), ("queued", 2), ("failed", 3)):
        jn = workers_mod.process_grade_job(job.id, model=FakeModel())
        assert jn is not None and jn.state == expected_state and jn.attempts == expected_attempts
    assert "Docker crashed" in (jn.error or "")


def test_two_grade_jobs_run_concurrently_sqlite_wal(db_session, monkeypatch):
    with Session(engine) as session:
        mode = session.exec(text("PRAGMA journal_mode")).scalar_one()
        assert str(mode).lower() == "wal"

    _recruiter, _assessment, questions, invites = _setup_two_question_assessment(db_session)
    cand = TestClient(app)
    tok = invites[0]["token"]
    assert cand.post(f"/api/t/{tok}/start", json={"candidate_name": "Concurrent"}).status_code == 201
    for q in questions:
        assert cand.post(f"/api/t/{tok}/questions/{q.id}/submit", json={
            "language": "python", "code": "print(int(input())*2)\n",
        }).status_code == 202

    jobs = list(db_session.exec(select(GradeJob).order_by(GradeJob.id)).all())
    assert len(jobs) == 2

    barrier = threading.Barrier(2, timeout=5)
    errors: list[Exception] = []

    def concurrent_fake_grade(*_args, **_kwargs):
        barrier.wait()
        return _stub_grade_ok(score=8.5)

    monkeypatch.setattr(workers_mod, "grade", concurrent_fake_grade)

    def run_one(jid: int) -> None:
        try:
            res = workers_mod.process_grade_job(jid, model=FakeModel())
            assert res is not None and res.state == "done"
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    t1 = threading.Thread(target=run_one, args=(jobs[0].id,))
    t2 = threading.Thread(target=run_one, args=(jobs[1].id,))
    t1.start()
    t2.start()
    t1.join(timeout=10)
    t2.join(timeout=10)

    assert not errors
    db_session.expire_all()
    all_jobs = list(db_session.exec(select(GradeJob)).all())
    assert all(j.state == "done" for j in all_jobs)
    assert len(list(db_session.exec(select(Grade)).all())) == 2


def test_integrity_events_logged_only(db_session):
    recruiter, assessment, questions, invites = _setup_two_question_assessment(db_session)
    tok_clean, tok_noisy = invites[0]["token"], invites[1]["token"]
    cand = TestClient(app)
    code = "print(int(input())*2)\n"

    assert cand.post(f"/api/t/{tok_clean}/start", json={"candidate_name": "Clean"}).status_code == 201
    assert cand.post(f"/api/t/{tok_noisy}/start", json={"candidate_name": "Noisy"}).status_code == 201

    for ev in (
        {"event_type": "tab_hidden"},
        {"event_type": "tab_visible"},
        {"event_type": "window_blur"},
        {"event_type": "paste", "char_count": 120},
    ):
        assert cand.post(f"/api/t/{tok_noisy}/integrity", json=ev).status_code == 204

    assert cand.post(f"/api/t/{tok_clean}/questions/{questions[0].id}/submit", json={"language": "python", "code": code}).status_code == 202
    assert cand.post(f"/api/t/{tok_noisy}/questions/{questions[0].id}/submit", json={"language": "python", "code": code}).status_code == 202

    jobs = list(db_session.exec(select(GradeJob).order_by(GradeJob.id)).all())
    for j in jobs:
        done = workers_mod.process_grade_job(j.id, model=FakeModel())
        assert done is not None and done.state == "done"

    grades = list(db_session.exec(select(Grade).order_by(Grade.id)).all())
    assert len(grades) == 2 and grades[0].score == grades[1].score

    events = list(db_session.exec(select(IntegrityEvent)).all())
    assert len(events) == 4
    assert any(e.event_type == "paste" and e.char_count == 120 for e in events)

    detail = recruiter.get(f"/api/assessments/{assessment['id']}").json()
    noisy_att = next(a for a in detail["attempts"] if a["candidate_name"] == "Noisy")
    assert noisy_att["integrity_counts"]["tab_hidden"] == 1
    assert noisy_att["integrity_counts"]["paste"] == 1
