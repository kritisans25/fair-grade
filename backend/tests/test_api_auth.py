"""API tests: auth cookies, cross-recruiter 404 isolation, CRUD, seed, and DB grading."""
from __future__ import annotations

from fastapi.testclient import TestClient
import pytest
from sqlmodel import select

from app import auth as auth_mod
from app.config import Settings
from app.grader import llm as llm_mod
from app.grader.sandbox import sandbox_mode
from app.main import app
from app.models import Question, TestCase as DBTestCase, User
from app.seed import seed_database
from tests.test_pipeline import FakeModel


def test_missing_session_secret_refuses_to_start(monkeypatch):
    monkeypatch.setattr(auth_mod, "settings", Settings(session_secret=""))
    with pytest.raises(RuntimeError, match="SESSION_SECRET"):
        auth_mod.require_session_secret()


def test_signup_login_logout_and_cookie_flags(db_session):
    client = TestClient(app)

    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/questions").status_code == 401

    r = client.post("/api/auth/signup", json={
        "email": "Alice@Example.com",
        "name": "Alice",
        "password": "password123",
    })
    assert r.status_code == 201
    assert r.json()["email"] == "alice@example.com"
    assert r.json()["role"] == "recruiter"

    set_cookie = r.headers.get("set-cookie", "").lower()
    assert "fairgrade_session=" in set_cookie
    assert "httponly" in set_cookie
    assert "samesite=lax" in set_cookie

    # Duplicate email rejected
    dup = client.post("/api/auth/signup", json={
        "email": "alice@example.com",
        "name": "Alice2",
        "password": "password123",
    })
    assert dup.status_code == 409

    assert client.get("/api/auth/me").status_code == 200

    # Logout clears session
    out = client.post("/api/auth/logout")
    assert out.status_code == 200
    assert client.get("/api/auth/me").status_code == 401

    # Wrong password and unknown email produce the exact same generic 401 error
    bad_pw = client.post("/api/auth/login", json={
        "email": "alice@example.com",
        "password": "wrong-password",
    })
    bad_email = client.post("/api/auth/login", json={
        "email": "nobody@example.com",
        "password": "wrong-password",
    })
    assert bad_pw.status_code == 401 and bad_email.status_code == 401
    assert bad_pw.json()["detail"] == bad_email.json()["detail"]

    # Valid login sets cookie and authenticates
    ok = client.post("/api/auth/login", json={
        "email": "alice@example.com",
        "password": "password123",
    })
    assert ok.status_code == 200
    assert "httponly" in ok.headers.get("set-cookie", "").lower()
    assert client.get("/api/auth/me").json()["email"] == "alice@example.com"


def test_question_crud_and_cross_recruiter_404(db_session):
    alice = TestClient(app)
    bob = TestClient(app)

    alice.post("/api/auth/signup", json={
        "email": "alice@example.com", "name": "Alice", "password": "password123",
    })
    bob.post("/api/auth/signup", json={
        "email": "bob@example.com", "name": "Bob", "password": "password123",
    })

    created = alice.post("/api/questions", json={
        "title": "Echo Int",
        "difficulty": "Easy",
        "statement": "Read n and print n.",
        "input_format": "One integer n",
        "output_format": "One integer n",
        "constraints": "1 <= n <= 100",
        "starter": "print(input())\n",
        "checker_kind": "tokens",
        "generator_source": "def gen(n, rng):\n    return f'{n}\\n'\n",
        "target_tier": 0,
        "rubric": [{"id": "echo", "description": "Prints input", "points": 10}],
        "status": "draft",
        "test_cases": [
            {"input_text": "7\n", "expected_output": "7", "is_sample": True, "order": 0},
        ],
    })
    assert created.status_code == 201
    qid = created.json()["id"]
    tid = created.json()["test_cases"][0]["id"]

    # Owner can list, read, update question & test cases (but cannot bypass gates via PATCH)
    assert len(alice.get("/api/questions").json()) == 1
    assert alice.patch(f"/api/questions/{qid}", json={"status": "verified"}).status_code == 400
    assert alice.patch(f"/api/questions/{qid}", json={"status": "published"}).status_code == 400
    assert alice.patch(f"/api/questions/{qid}", json={"title": "Echo Int v2"}).json()["title"] == "Echo Int v2"
    added_test = alice.post(f"/api/questions/{qid}/tests", json={
        "input_text": "42\n", "expected_output": "42", "is_sample": False, "order": 1,
    })
    assert added_test.status_code == 201
    tid2 = added_test.json()["id"]
    assert alice.patch(f"/api/questions/{qid}/tests/{tid2}", json={"expected_output": "42"}).status_code == 200
    assert len(alice.get(f"/api/questions/{qid}/tests").json()) == 2

    # Bob cannot read, modify, delete, or try Alice's question (404, not 403)
    assert bob.get("/api/questions").json() == []
    for resp in (
        bob.get(f"/api/questions/{qid}"),
        bob.patch(f"/api/questions/{qid}", json={"title": "Stolen"}),
        bob.delete(f"/api/questions/{qid}"),
        bob.get(f"/api/questions/{qid}/tests"),
        bob.post(f"/api/questions/{qid}/tests", json={"input_text": "1\n", "expected_output": "1"}),
        bob.patch(f"/api/questions/{qid}/tests/{tid}", json={"expected_output": "9"}),
        bob.delete(f"/api/questions/{qid}/tests/{tid}"),
        bob.post(f"/api/questions/{qid}/try", json={"code": "print(input())\n"}),
    ):
        assert resp.status_code == 404

    assert alice.delete(f"/api/questions/{qid}/tests/{tid2}").status_code == 204
    assert alice.delete(f"/api/questions/{qid}").status_code == 204
    assert alice.get(f"/api/questions/{qid}").status_code == 404


def test_seed_is_idempotent(db_session):
    first = seed_database(db_session)
    assert first["user_created"] is True
    assert first["questions_created"] == 4
    assert first["questions_skipped"] == 0

    second = seed_database(db_session)
    assert second["user_created"] is False
    assert second["questions_created"] == 0
    assert second["questions_skipped"] == 4

    assert len(db_session.exec(select(User)).all()) == 1
    assert len(db_session.exec(select(Question)).all()) == 4
    assert len(db_session.exec(select(DBTestCase)).all()) == 31


@pytest.mark.skipif(
    sandbox_mode() != "docker",
    reason="Timing-based growth classification requires SANDBOX=docker (~250ms local start-up noise on Windows)",
)
def test_seed_idempotent_and_try_through_database(db_session, monkeypatch):
    first = seed_database(db_session)
    assert first["user_created"] is True
    assert first["questions_created"] == 4
    assert first["questions_skipped"] == 0

    second = seed_database(db_session)
    assert second["user_created"] is False
    assert second["questions_created"] == 0
    assert second["questions_skipped"] == 4

    assert len(db_session.exec(select(User)).all()) == 1
    assert len(db_session.exec(select(Question)).all()) == 4
    assert len(db_session.exec(select(DBTestCase)).all()) == 31

    monkeypatch.setattr(llm_mod, "default_model", lambda: FakeModel())

    client = TestClient(app)
    login_resp = client.post("/api/auth/login", json={
        "email": first["email"],
        "password": "demo-recruiter-pass",
    })
    assert login_resp.status_code == 200

    questions = client.get("/api/questions").json()
    assert len(questions) == 4
    assert all(q["status"] == "published" for q in questions)

    two_sum = next(q for q in questions if q["title"] == "Two Sum")
    detail = client.get(f"/api/questions/{two_sum['id']}").json()
    samples = {s["name"]: s["code"] for s in detail["samples"]}

    opt = client.post(f"/api/questions/{two_sum['id']}/try", json={
        "code": samples["Optimal (hash map)"],
    })
    assert opt.status_code == 200
    assert opt.json()["score"] == 10.0
    assert opt.json()["verdict"] == "Correct and efficient"

    bf = client.post(f"/api/questions/{two_sum['id']}/try", json={
        "code": samples["Brute force"],
    })
    assert bf.status_code == 200
    assert bf.json()["verdict"] == "Correct, but brute force"
    assert 5 <= bf.json()["score"] <= 7
