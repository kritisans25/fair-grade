"""HTTP API: auth, question/test CRUD, and grading."""
from __future__ import annotations

import os
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Response, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import func
from sqlmodel import Session, delete, select

from .auth import (
    clear_session_cookie,
    get_current_user,
    get_owned_question,
    hash_password,
    require_session_secret,
    set_session_cookie,
    verify_dummy,
    verify_password,
)
from .config import settings
from .db import get_session
from .grader.pipeline import grade
from .grader.sandbox import SandboxError, sandbox_mode
from .grader.spec import TIERS, Criterion, QuestionSpec
from .models import Question, TestCase, User, utcnow
from .schemas import (
    LoginRequest,
    QuestionCreate,
    QuestionDetail,
    QuestionSummary,
    QuestionUpdate,
    SignupRequest,
    TestCaseCreate,
    TestCaseRead,
    TestCaseUpdate,
    TryRequest,
    UserRead,
)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if "PYTEST_CURRENT_TEST" not in os.environ:
        require_session_secret()
    yield


app = FastAPI(title="FairGrade", version="2.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.cors_origins),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["*"],
)


# --- helpers ------------------------------------------------------------------

def _user_read(user: User) -> UserRead:
    assert user.id is not None
    return UserRead(
        id=user.id,
        email=user.email,
        name=user.name,
        role=user.role,
        created_at=user.created_at,
    )


def _ordered_tests(question_id: int, session: Session) -> list[TestCase]:
    return list(
        session.exec(
            select(TestCase)
            .where(TestCase.question_id == question_id)
            .order_by(TestCase.order, TestCase.id)
        ).all()
    )


def _question_summary(q: Question, test_count: int) -> QuestionSummary:
    assert q.id is not None
    return QuestionSummary(
        id=q.id,
        title=q.title,
        difficulty=q.difficulty,
        status=q.status,
        target_tier=q.target_tier,
        target=TIERS[q.target_tier],
        test_count=test_count,
        created_at=q.created_at,
        updated_at=q.updated_at,
    )


def _question_detail(q: Question, tests: list[TestCase]) -> QuestionDetail:
    assert q.id is not None
    return QuestionDetail(
        id=q.id,
        title=q.title,
        difficulty=q.difficulty,
        status=q.status,
        target_tier=q.target_tier,
        target=TIERS[q.target_tier],
        test_count=len(tests),
        created_at=q.created_at,
        updated_at=q.updated_at,
        statement=q.statement,
        input_format=q.input_format,
        output_format=q.output_format,
        constraints=q.constraints,
        starter=q.starter,
        checker_kind=q.checker_kind,
        custom_checker=q.custom_checker,
        generator_source=q.generator_source,
        start_n=q.start_n,
        max_n=q.max_n,
        rubric=list(q.rubric),
        reference_solution=q.reference_solution,
        reference_language=q.reference_language,
        samples=list(q.samples),
        test_cases=[
            TestCaseRead(
                id=t.id,
                question_id=t.question_id,
                input_text=t.input_text,
                expected_output=t.expected_output,
                is_sample=t.is_sample,
                origin=t.origin,
                order=t.order,
            )
            for t in tests
            if t.id is not None
        ],
    )


def question_to_spec(q: Question, tests: list[TestCase]) -> QuestionSpec:
    """Convert ORM rows into a detached QuestionSpec for the grading pipeline."""
    assert q.id is not None
    rubric = tuple(
        Criterion(id=str(c["id"]), description=str(c["description"]), points=int(c["points"]))
        for c in (q.rubric or [])
    )
    test_cases = tuple(
        {"name": f"test {idx + 1}", "input": t.input_text, "expected": t.expected_output}
        for idx, t in enumerate(tests)
    )
    return QuestionSpec(
        id=q.id,
        title=q.title,
        difficulty=q.difficulty,
        statement=q.statement,
        input_format=q.input_format,
        output_format=q.output_format,
        constraints=q.constraints,
        checker=q.checker_kind,
        check_source=q.custom_checker,
        gen_source=q.generator_source,
        start_n=q.start_n,
        max_n=q.max_n,
        target_tier=q.target_tier,
        rubric=rubric,
        test_cases=test_cases,
        language=q.reference_language or "python",
        reference_solution=q.reference_solution or "",
    )


# --- health -------------------------------------------------------------------

@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "sandbox": sandbox_mode(),
        "llm": bool(settings.openai_api_key),
        "model": settings.openai_model,
    }


# --- auth ---------------------------------------------------------------------

@app.post("/api/auth/signup", response_model=UserRead, status_code=status.HTTP_201_CREATED)
def signup(req: SignupRequest, response: Response, session: Session = Depends(get_session)):
    email = req.email.strip().lower()
    if "@" not in email or "." not in email.split("@", 1)[-1]:
        raise HTTPException(400, "Please enter a valid email address")
    if session.exec(select(User).where(User.email == email)).first() is not None:
        raise HTTPException(409, "An account with this email already exists")
    user = User(
        email=email,
        name=req.name.strip(),
        password_hash=hash_password(req.password),
        role="recruiter",
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    assert user.id is not None
    set_session_cookie(response, user.id)
    return _user_read(user)


@app.post("/api/auth/login", response_model=UserRead)
def login(req: LoginRequest, response: Response, session: Session = Depends(get_session)):
    email = req.email.strip().lower()
    user = session.exec(select(User).where(User.email == email)).first()
    if user is None:
        verify_dummy(req.password)
        raise HTTPException(401, "Invalid email or password")
    if not verify_password(req.password, user.password_hash):
        raise HTTPException(401, "Invalid email or password")
    assert user.id is not None
    set_session_cookie(response, user.id)
    return _user_read(user)


@app.post("/api/auth/logout")
def logout(response: Response):
    clear_session_cookie(response)
    return {"ok": True}


@app.get("/api/auth/me", response_model=UserRead)
def me(user: User = Depends(get_current_user)):
    return _user_read(user)


# --- questions & test cases ---------------------------------------------------

@app.get("/api/questions", response_model=list[QuestionSummary])
def list_questions(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    questions = list(
        session.exec(
            select(Question).where(Question.owner_id == user.id).order_by(Question.id)
        ).all()
    )
    if not questions:
        return []
    q_ids = [q.id for q in questions if q.id is not None]
    counts_rows = session.exec(
        select(TestCase.question_id, func.count(TestCase.id))
        .where(TestCase.question_id.in_(q_ids))
        .group_by(TestCase.question_id)
    ).all()
    counts = {qid: cnt for qid, cnt in counts_rows}
    return [_question_summary(q, counts.get(q.id, 0)) for q in questions]


@app.post("/api/questions", response_model=QuestionDetail, status_code=status.HTTP_201_CREATED)
def create_question(
    req: QuestionCreate,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    assert user.id is not None
    if req.checker_kind == "custom" and not (req.custom_checker or "").strip():
        raise HTTPException(400, "custom_checker is required when checker_kind is 'custom'")
    q = Question(
        owner_id=user.id,
        title=req.title.strip(),
        difficulty=req.difficulty.strip() or "Medium",
        statement=req.statement,
        input_format=req.input_format,
        output_format=req.output_format,
        constraints=req.constraints,
        starter=req.starter,
        checker_kind=req.checker_kind,
        custom_checker=req.custom_checker,
        generator_source=req.generator_source,
        start_n=req.start_n,
        max_n=req.max_n,
        target_tier=req.target_tier,
        rubric=[c.model_dump() for c in req.rubric],
        reference_solution=req.reference_solution,
        reference_language=req.reference_language,
        samples=[s.model_dump() for s in req.samples],
        status=req.status,
    )
    session.add(q)
    session.flush()
    assert q.id is not None
    for idx, tc in enumerate(req.test_cases):
        session.add(
            TestCase(
                question_id=q.id,
                input_text=tc.input_text,
                expected_output=tc.expected_output,
                is_sample=tc.is_sample,
                origin=tc.origin,
                order=tc.order if tc.order else idx,
            )
        )
    session.commit()
    session.refresh(q)
    return _question_detail(q, _ordered_tests(q.id, session))


@app.get("/api/questions/{question_id}", response_model=QuestionDetail)
def get_question(
    question_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    q = get_owned_question(question_id, user, session)
    assert q.id is not None
    return _question_detail(q, _ordered_tests(q.id, session))


@app.patch("/api/questions/{question_id}", response_model=QuestionDetail)
def update_question(
    question_id: int,
    req: QuestionUpdate,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    q = get_owned_question(question_id, user, session)
    data = req.model_dump(exclude_unset=True)
    if "rubric" in data and data["rubric"] is not None:
        data["rubric"] = [c.model_dump() for c in req.rubric or []]
    if "samples" in data and data["samples"] is not None:
        data["samples"] = [s.model_dump() for s in req.samples or []]
    for field_name, value in data.items():
        setattr(q, field_name, value)
    if q.checker_kind == "custom" and not (q.custom_checker or "").strip():
        raise HTTPException(400, "custom_checker is required when checker_kind is 'custom'")
    q.updated_at = utcnow()
    session.add(q)
    session.commit()
    session.refresh(q)
    assert q.id is not None
    return _question_detail(q, _ordered_tests(q.id, session))


@app.delete("/api/questions/{question_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_question(
    question_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    q = get_owned_question(question_id, user, session)
    assert q.id is not None
    session.exec(delete(TestCase).where(TestCase.question_id == q.id))
    session.delete(q)
    session.commit()


@app.get("/api/questions/{question_id}/tests", response_model=list[TestCaseRead])
def list_tests(
    question_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    q = get_owned_question(question_id, user, session)
    assert q.id is not None
    return [
        TestCaseRead(
            id=t.id,
            question_id=t.question_id,
            input_text=t.input_text,
            expected_output=t.expected_output,
            is_sample=t.is_sample,
            origin=t.origin,
            order=t.order,
        )
        for t in _ordered_tests(q.id, session)
        if t.id is not None
    ]


@app.post("/api/questions/{question_id}/tests", response_model=TestCaseRead, status_code=status.HTTP_201_CREATED)
def create_test(
    question_id: int,
    req: TestCaseCreate,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    q = get_owned_question(question_id, user, session)
    assert q.id is not None
    tc = TestCase(
        question_id=q.id,
        input_text=req.input_text,
        expected_output=req.expected_output,
        is_sample=req.is_sample,
        origin=req.origin,
        order=req.order,
    )
    q.updated_at = utcnow()
    session.add(tc)
    session.add(q)
    session.commit()
    session.refresh(tc)
    assert tc.id is not None
    return TestCaseRead(
        id=tc.id,
        question_id=tc.question_id,
        input_text=tc.input_text,
        expected_output=tc.expected_output,
        is_sample=tc.is_sample,
        origin=tc.origin,
        order=tc.order,
    )


@app.patch("/api/questions/{question_id}/tests/{test_id}", response_model=TestCaseRead)
def update_test(
    question_id: int,
    test_id: int,
    req: TestCaseUpdate,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    q = get_owned_question(question_id, user, session)
    assert q.id is not None
    tc = session.exec(
        select(TestCase).where(TestCase.id == test_id, TestCase.question_id == q.id)
    ).first()
    if tc is None:
        raise HTTPException(404, "Test case not found")
    for field_name, value in req.model_dump(exclude_unset=True).items():
        setattr(tc, field_name, value)
    q.updated_at = utcnow()
    session.add(tc)
    session.add(q)
    session.commit()
    session.refresh(tc)
    assert tc.id is not None
    return TestCaseRead(
        id=tc.id,
        question_id=tc.question_id,
        input_text=tc.input_text,
        expected_output=tc.expected_output,
        is_sample=tc.is_sample,
        origin=tc.origin,
        order=tc.order,
    )


@app.delete("/api/questions/{question_id}/tests/{test_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_test(
    question_id: int,
    test_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    q = get_owned_question(question_id, user, session)
    assert q.id is not None
    tc = session.exec(
        select(TestCase).where(TestCase.id == test_id, TestCase.question_id == q.id)
    ).first()
    if tc is None:
        raise HTTPException(404, "Test case not found")
    q.updated_at = utcnow()
    session.delete(tc)
    session.add(q)
    session.commit()


# --- grading ("try this question") ------------------------------------------

@app.post("/api/questions/{question_id}/try")
def try_question(
    question_id: int,
    req: TryRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):  # sync: FastAPI runs it in a worker thread
    q = get_owned_question(question_id, user, session)
    assert q.id is not None
    if not req.code.strip():
        raise HTTPException(400, "Submission is empty")
    tests = _ordered_tests(q.id, session)
    if not tests:
        raise HTTPException(400, "Question has no test cases")
    spec = question_to_spec(q, tests)
    try:
        return grade(spec, req.code)
    except SandboxError as e:
        raise HTTPException(503, str(e))
