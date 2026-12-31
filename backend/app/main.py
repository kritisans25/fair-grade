"""HTTP API: auth, question/test CRUD, and grading."""
from __future__ import annotations

import os
import threading
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Response, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import func
from sqlmodel import Session, delete, select

from .assessments import router as assessments_router
from .results import router as results_router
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
from .db import engine, get_session
from .grader import llm as llm_mod
from .grader.authoring import (
    AuthoringError,
    generate_and_verify,
    run_all_gates,
    summarize_llm_usage,
)
from .grader.pipeline import grade
from .grader.runners import RUNNERS
from .grader.sandbox import SandboxError, cleanup_leftover_containers, sandbox_mode
from .grader.spec import TIERS, Criterion, QuestionSpec
from .models import Question, QuestionJob, TestCase, User, utcnow
from .schemas import (
    JobRead,
    LoginRequest,
    QuestionCreate,
    QuestionDetail,
    QuestionGenerateRequest,
    QuestionSummary,
    QuestionUpdate,
    SignupRequest,
    TestCaseCreate,
    TestCaseRead,
    TestCaseUpdate,
    TryRequest,
    UserRead,
)

from .workers import start_background_workers, stop_background_workers


VERIFICATION_SENSITIVE_FIELDS = frozenset({
    "reference_solution",
    "reference_language",
    "brute_force_solution",
    "generator_source",
    "gen_small_source",
    "validate_source",
    "checker_kind",
    "custom_checker",
    "start_n",
    "max_n",
    "rubric",
})


@asynccontextmanager
async def lifespan(_app: FastAPI):
    is_test = "PYTEST_CURRENT_TEST" in os.environ
    if not is_test:
        require_session_secret()
    cleanup_leftover_containers()
    if not is_test:
        start_background_workers()
    try:
        yield
    finally:
        if not is_test:
            stop_background_workers()


app = FastAPI(title="FairGrade", version="2.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.cors_origins),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["*"],
)
app.include_router(assessments_router)
app.include_router(results_router)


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
    usage = list(q.llm_usage or [])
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
        brute_force_solution=q.brute_force_solution or "",
        gen_small_source=q.gen_small_source or "",
        validate_source=q.validate_source or "",
        raw_prompt=q.raw_prompt or "",
        samples=list(q.samples),
        verification_results=dict(q.verification_results or {}),
        llm_usage=usage,
        llm_summary=summarize_llm_usage(usage),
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


def _job_read(job: QuestionJob) -> JobRead:
    assert job.id is not None
    return JobRead(
        id=job.id,
        question_id=job.question_id,
        kind=job.kind,
        status=job.status,
        step=job.step,
        progress=job.progress,
        error=job.error,
        created_at=job.created_at,
        updated_at=job.updated_at,
    )


def _mark_verification_stale(q: Question, reason: str) -> None:
    q.status = "draft"
    vr = dict(q.verification_results or {})
    if vr:
        vr["stale"] = True
        vr["stale_reason"] = reason
        q.verification_results = vr


def _update_job(job_id: int, **fields) -> None:
    with Session(engine) as session:
        job = session.get(QuestionJob, job_id)
        if job is None:
            return
        for k, v in fields.items():
            setattr(job, k, v)
        job.updated_at = utcnow()
        session.add(job)
        session.commit()


def _run_generate_job(
    job_id: int,
    owner_id: int,
    raw_text: str,
    recruiter_samples: list[dict],
) -> None:
    _update_job(job_id, status="running", step="Preparing draft request…", progress=5)
    model = llm_mod.default_model()
    if model is None:
        _update_job(job_id, status="failed", step="Failed", error="OPENAI_API_KEY is not configured.", progress=100)
        return

    def _on_progress(step: str, pct: int) -> None:
        _update_job(job_id, status="running", step=step, progress=pct)

    try:
        res = generate_and_verify(
            raw_text,
            model,
            recruiter_samples=recruiter_samples or None,
            on_progress=_on_progress,
        )
    except (AuthoringError, SandboxError) as e:
        _update_job(job_id, status="failed", step="Failed", error=str(e), progress=100)
        return
    except Exception as e:  # noqa: BLE001
        _update_job(job_id, status="failed", step="Failed", error=f"Unexpected error: {e}", progress=100)
        return

    draft = res["draft"]
    verification = {
        "gates": res["gates"],
        "verified": res["verified"],
        "sandbox": res["sandbox"],
        "verified_at": res["verified_at"],
        "repair_attempted": res["repair_attempted"],
        "repaired_from_gates": res["repaired_from_gates"],
        "repair_error": res.get("repair_error"),
        "stale": False,
    }
    with Session(engine) as session:
        q = Question(
            owner_id=owner_id,
            title=draft.title.strip(),
            difficulty=draft.difficulty.strip() or "Medium",
            statement=draft.statement,
            input_format=draft.input_format,
            output_format=draft.output_format,
            constraints=draft.constraints,
            starter=draft.starter,
            checker_kind=draft.checker_kind,
            custom_checker=draft.custom_checker,
            generator_source=draft.gen_source,
            gen_small_source=draft.gen_small_source,
            validate_source=draft.validate_source,
            raw_prompt=raw_text,
            start_n=draft.start_n,
            max_n=draft.max_n,
            target_tier=draft.target_tier,
            rubric=[c.model_dump() for c in draft.rubric],
            reference_solution=draft.reference_solution,
            reference_language="python",
            brute_force_solution=draft.brute_force_solution,
            samples=[],
            verification_results=verification,
            llm_usage=res["llm_usage"],
            status="verified" if res["verified"] else "draft",
        )
        session.add(q)
        session.flush()
        assert q.id is not None

        computed_by_input = {t["input_text"]: t["expected_output"] for t in res["computed_tests"]}
        order = 0
        for s in draft.sample_tests:
            expected = computed_by_input.get(s.input_text, s.expected_output)
            session.add(
                TestCase(
                    question_id=q.id,
                    input_text=s.input_text,
                    expected_output=expected,
                    is_sample=True,
                    origin="author",
                    order=order,
                )
            )
            order += 1
        for inp in draft.edge_case_inputs:
            session.add(
                TestCase(
                    question_id=q.id,
                    input_text=inp,
                    expected_output=computed_by_input.get(inp, ""),
                    is_sample=False,
                    origin="generated",
                    order=order,
                )
            )
            order += 1

        job = session.get(QuestionJob, job_id)
        if job is not None:
            job.question_id = q.id
            job.status = "done"
            job.step = "Verified and ready for review." if res["verified"] else "Draft saved — review failing gates."
            job.progress = 100
            job.updated_at = utcnow()
            session.add(job)
        session.commit()


def _run_verify_job(job_id: int, question_id: int) -> None:
    _update_job(job_id, status="running", step="Running verification gates G1–G8…", progress=25)
    with Session(engine) as session:
        q = session.get(Question, question_id)
        if q is None:
            _update_job(job_id, status="failed", step="Failed", error="Question not found.", progress=100)
            return
        tests = _ordered_tests(question_id, session)
        samples = [
            {"input_text": t.input_text, "expected_output": t.expected_output}
            for t in tests
            if t.is_sample
        ]
        edge_cases = [t.input_text for t in tests if not t.is_sample and t.origin == "generated"]
        extra_tests = [
            {
                "input_text": t.input_text,
                "expected_output": t.expected_output,
                "is_sample": False,
                "origin": t.origin,
            }
            for t in tests
            if not t.is_sample and t.origin != "generated"
        ]
        payload = {
            "reference_solution": q.reference_solution,
            "brute_force_solution": q.brute_force_solution or "",
            "gen_small_source": q.gen_small_source or "",
            "gen_source": q.generator_source,
            "validate_source": q.validate_source or "",
            "checker_kind": q.checker_kind,
            "custom_checker": q.custom_checker,
            "samples": samples,
            "edge_cases": edge_cases,
            "extra_tests": extra_tests,
            "start_n": q.start_n,
            "max_n": q.max_n,
            "rubric": list(q.rubric or []),
            "language": q.reference_language or "python",
        }

    try:
        res = run_all_gates(**payload)
    except SandboxError as e:
        _update_job(job_id, status="failed", step="Failed", error=str(e), progress=100)
        return
    except Exception as e:  # noqa: BLE001
        _update_job(job_id, status="failed", step="Failed", error=f"Unexpected error: {e}", progress=100)
        return

    with Session(engine) as session:
        q = session.get(Question, question_id)
        if q is None:
            _update_job(job_id, status="failed", step="Failed", error="Question not found.", progress=100)
            return
        computed_by_input = {t["input_text"]: t["expected_output"] for t in res["computed_tests"]}
        tests = _ordered_tests(question_id, session)
        for tc in tests:
            if tc.input_text in computed_by_input:
                new_exp = computed_by_input[tc.input_text]
                if tc.expected_output != new_exp:
                    tc.expected_output = new_exp
                    session.add(tc)
        prev_vr = dict(q.verification_results or {})
        q.verification_results = {
            "gates": res["gates"],
            "verified": res["verified"],
            "sandbox": res["sandbox"],
            "verified_at": res["verified_at"],
            "repair_attempted": prev_vr.get("repair_attempted", False),
            "repaired_from_gates": prev_vr.get("repaired_from_gates", []),
            "repair_error": prev_vr.get("repair_error"),
            "stale": False,
        }
        q.status = "verified" if res["verified"] else "draft"
        q.updated_at = utcnow()
        session.add(q)

        job = session.get(QuestionJob, job_id)
        if job is not None:
            job.status = "done"
            job.step = "All required gates passed." if res["verified"] else "Checks complete — some gates failed."
            job.progress = 100
            job.updated_at = utcnow()
            session.add(job)
        session.commit()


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
        reference_language=q.reference_language or "python",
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
    if "status" in data and data["status"] in ("verified", "published"):
        if data["status"] != q.status:
            raise HTTPException(
                400,
                "Status cannot be set directly to verified or published. "
                "Re-run checks to verify, then use /publish.",
            )
    if "rubric" in data and data["rubric"] is not None:
        data["rubric"] = [c.model_dump() for c in req.rubric or []]
    if "samples" in data and data["samples"] is not None:
        data["samples"] = [s.model_dump() for s in req.samples or []]

    changed_sensitive: list[str] = []
    for field_name, value in data.items():
        if field_name in VERIFICATION_SENSITIVE_FIELDS and getattr(q, field_name) != value:
            changed_sensitive.append(field_name)
        setattr(q, field_name, value)
    if q.checker_kind == "custom" and not (q.custom_checker or "").strip():
        raise HTTPException(400, "custom_checker is required when checker_kind is 'custom'")
    if changed_sensitive:
        _mark_verification_stale(
            q, f"Edited {', '.join(sorted(changed_sensitive))}; re-run checks to verify."
        )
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
    _mark_verification_stale(q, "Test case added; re-run checks to verify.")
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
    changed = False
    for field_name, value in req.model_dump(exclude_unset=True).items():
        if getattr(tc, field_name) != value:
            changed = True
        setattr(tc, field_name, value)
    if changed:
        _mark_verification_stale(q, "Test case edited; re-run checks to verify.")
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
    _mark_verification_stale(q, "Test case deleted; re-run checks to verify.")
    q.updated_at = utcnow()
    session.delete(tc)
    session.add(q)
    session.commit()


# --- AI authoring, verification gates, background jobs, publish ---------------

@app.post("/api/questions/generate", response_model=JobRead, status_code=status.HTTP_202_ACCEPTED)
def generate_question(
    req: QuestionGenerateRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    assert user.id is not None
    if llm_mod.default_model() is None:
        raise HTTPException(503, "OPENAI_API_KEY is not configured on the server.")
    job = QuestionJob(
        owner_id=user.id,
        question_id=None,
        kind="generate",
        status="queued",
        step="Queued for drafting…",
        progress=0,
    )
    session.add(job)
    session.commit()
    session.refresh(job)
    assert job.id is not None
    recruiter_samples = [s.model_dump() for s in req.sample_tests]
    worker = threading.Thread(
        target=_run_generate_job,
        args=(job.id, user.id, req.raw_text, recruiter_samples),
        daemon=True,
    )
    worker.start()
    return _job_read(job)


@app.post("/api/questions/{question_id}/verify", response_model=JobRead, status_code=status.HTTP_202_ACCEPTED)
def verify_question(
    question_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    q = get_owned_question(question_id, user, session)
    assert user.id is not None and q.id is not None
    job = QuestionJob(
        owner_id=user.id,
        question_id=q.id,
        kind="verify",
        status="queued",
        step="Queued for verification…",
        progress=0,
    )
    session.add(job)
    session.commit()
    session.refresh(job)
    assert job.id is not None
    worker = threading.Thread(
        target=_run_verify_job,
        args=(job.id, q.id),
        daemon=True,
    )
    worker.start()
    return _job_read(job)


@app.post("/api/questions/{question_id}/publish", response_model=QuestionDetail)
def publish_question(
    question_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    q = get_owned_question(question_id, user, session)
    assert q.id is not None
    if q.status == "published":
        return _question_detail(q, _ordered_tests(q.id, session))
    if q.status != "verified":
        raise HTTPException(
            400,
            "Only verified questions can be published. Pass gates G1–G5, G7, and G8 first.",
        )
    q.status = "published"
    q.updated_at = utcnow()
    session.add(q)
    session.commit()
    session.refresh(q)
    return _question_detail(q, _ordered_tests(q.id, session))


@app.get("/api/jobs/{job_id}", response_model=JobRead)
def get_job(
    job_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    job = session.exec(
        select(QuestionJob).where(QuestionJob.id == job_id, QuestionJob.owner_id == user.id)
    ).first()
    if job is None:
        raise HTTPException(404, "Job not found")
    return _job_read(job)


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
    lang = req.language.strip().lower()
    if lang not in RUNNERS:
        supported = ", ".join(sorted(RUNNERS))
        raise HTTPException(400, f"Unsupported language '{lang}'. Supported: {supported}")
    tests = _ordered_tests(q.id, session)
    if not tests:
        raise HTTPException(400, "Question has no test cases")
    spec = question_to_spec(q, tests)
    try:
        return grade(spec, req.code, language=lang)
    except SandboxError as e:
        raise HTTPException(503, str(e))
