"""Background grading queue worker threads and expired-attempt deadline sweep."""
from __future__ import annotations

import logging
import threading
from datetime import datetime

from sqlalchemy import update
from sqlmodel import Session, select

from .config import settings
from .db import engine
from .grader import llm as llm_mod
from .grader.pipeline import grade
from .grader.sandbox import SandboxError
from .grader.spec import Criterion, QuestionSpec
from .models import (
    Attempt,
    Draft,
    Grade,
    GradeJob,
    Question,
    Submission,
    TestCase,
    as_utc,
    utcnow,
)

logger = logging.getLogger(__name__)

MAX_RETRIES = 2
MAX_ATTEMPTS = 1 + MAX_RETRIES  # 1 initial run + 2 retries

_stop_event = threading.Event()
_wake_event = threading.Event()
_threads: list[threading.Thread] = []
_threads_lock = threading.Lock()


def build_question_spec(q: Question, tests: list[TestCase], language: str) -> QuestionSpec:
    """Convert ORM question + test rows into a detached QuestionSpec."""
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
        language=language,
        reference_solution=q.reference_solution or "",
    )


def wake_grading_workers() -> None:
    """Signal grading worker threads to look for queued jobs immediately."""
    _wake_event.set()


def submit_unsubmitted_drafts(
    session: Session,
    attempt: Attempt,
    source: str,
    now: datetime,
) -> list[GradeJob]:
    """Create a locked Submission + queued GradeJob for every drafted question not yet submitted."""
    assert attempt.id is not None
    existing_qids = set(
        session.exec(
            select(Submission.question_id).where(Submission.attempt_id == attempt.id)
        ).all()
    )
    drafts = list(
        session.exec(
            select(Draft)
            .where(Draft.attempt_id == attempt.id)
            .order_by(Draft.question_id)
        ).all()
    )
    jobs: list[GradeJob] = []
    for draft in drafts:
        if draft.question_id in existing_qids:
            continue
        sub = Submission(
            attempt_id=attempt.id,
            question_id=draft.question_id,
            language=draft.language,
            code=draft.code,
            source=source,
            created_at=now,
        )
        session.add(sub)
        session.flush()
        assert sub.id is not None
        job = GradeJob(
            submission_id=sub.id,
            state="queued",
            attempts=0,
            error=None,
            created_at=now,
            updated_at=now,
        )
        session.add(job)
        jobs.append(job)
    return jobs


def sweep_expired_attempts(now: datetime | None = None) -> int:
    """Mark expired in-progress attempts and submit their latest saved drafts."""
    ref_now = as_utc(now) or utcnow()
    with Session(engine) as session:
        candidates = list(
            session.exec(
                select(Attempt).where(
                    Attempt.status == "in_progress",
                    Attempt.deadline <= ref_now,
                )
            ).all()
        )
        # Re-check with UTC normalization in Python in case SQLite stored mixed formats.
        expired_ids = [
            a.id for a in candidates
            if a.id is not None and (as_utc(a.deadline) or ref_now) <= ref_now
        ]
        if not expired_ids:
            return 0

        swept = 0
        created_jobs = 0
        for attempt_id in expired_ids:
            res = session.exec(
                update(Attempt)
                .where(Attempt.id == attempt_id, Attempt.status == "in_progress")
                .values(status="expired", submitted_at=ref_now)
            )
            if res.rowcount != 1:
                continue
            attempt = session.get(Attempt, attempt_id)
            if attempt is None:
                continue
            jobs = submit_unsubmitted_drafts(session, attempt, source="sweep", now=ref_now)
            created_jobs += len(jobs)
            swept += 1

        if swept:
            session.commit()
            if created_jobs:
                wake_grading_workers()
        return swept


def _llm_error_from_result(result: dict) -> str | None:
    """Detect LLM failures that pipeline.grade() caught internally."""
    repair = result.get("repair") or {}
    if repair.get("error"):
        return f"LLM repair error: {repair['error']}"
    logic = result.get("logic") or {}
    if not logic.get("available") and logic.get("error"):
        return f"LLM logic review error: {logic['error']}"
    return None


def _claim_job(job_id: int) -> tuple[int, int] | None:
    """Atomically transition a queued job to running; return (submission_id, attempt_num)."""
    now = utcnow()
    with Session(engine) as session:
        res = session.exec(
            update(GradeJob)
            .where(GradeJob.id == job_id, GradeJob.state == "queued")
            .values(state="running", attempts=GradeJob.attempts + 1, updated_at=now)
        )
        if res.rowcount != 1:
            return None
        session.commit()
        job = session.get(GradeJob, job_id)
        if job is None:
            return None
        return job.submission_id, job.attempts


def _next_queued_job_id() -> int | None:
    with Session(engine) as session:
        row = session.exec(
            select(GradeJob.id)
            .where(GradeJob.state == "queued")
            .order_by(GradeJob.updated_at, GradeJob.id)
            .limit(1)
        ).first()
        return int(row) if row is not None else None


def _record_job_failure(job_id: int, attempts: int, error_message: str) -> GradeJob | None:
    now = utcnow()
    final_state = "failed" if attempts >= MAX_ATTEMPTS else "queued"
    with Session(engine) as session:
        job = session.get(GradeJob, job_id)
        if job is None:
            return None
        job.state = final_state
        job.error = error_message[:2000]
        job.updated_at = now
        session.add(job)
        session.commit()
        session.refresh(job)
        return job


def _record_job_success(job_id: int, submission_id: int, result: dict) -> GradeJob | None:
    now = utcnow()
    score = float(result.get("score", 0.0))
    with Session(engine) as session:
        existing_grade = session.exec(
            select(Grade).where(Grade.submission_id == submission_id)
        ).first()
        if existing_grade is None:
            session.add(
                Grade(
                    submission_id=submission_id,
                    result_json=result,
                    score=score,
                    created_at=now,
                )
            )
        else:
            existing_grade.result_json = result
            existing_grade.score = score
            existing_grade.created_at = now
            session.add(existing_grade)

        job = session.get(GradeJob, job_id)
        if job is None:
            session.commit()
            return None
        job.state = "done"
        job.error = None
        job.updated_at = now
        session.add(job)
        session.commit()
        session.refresh(job)
        return job


def process_grade_job(
    job_id: int,
    model=None,
    use_default_model: bool = True,
) -> GradeJob | None:
    """Process one queued GradeJob synchronously. Safe to call directly in tests."""
    claimed = _claim_job(job_id)
    if claimed is None:
        return None
    submission_id, attempt_num = claimed

    with Session(engine) as session:
        sub = session.get(Submission, submission_id)
        if sub is None:
            return _record_job_failure(job_id, MAX_ATTEMPTS, "Submission not found.")
        q = session.get(Question, sub.question_id)
        if q is None:
            return _record_job_failure(job_id, MAX_ATTEMPTS, "Question not found.")
        tests = list(
            session.exec(
                select(TestCase)
                .where(TestCase.question_id == q.id)
                .order_by(TestCase.order, TestCase.id)
            ).all()
        )
        if not tests:
            return _record_job_failure(job_id, MAX_ATTEMPTS, "Question has no test cases.")
        code = sub.code
        spec = build_question_spec(q, tests, language=sub.language)

    resolved_model = model if model is not None else (llm_mod.default_model() if use_default_model else None)

    try:
        result = grade(spec, code, model=resolved_model, use_default_model=False)
    except (SandboxError, llm_mod.LLMError) as exc:
        logger.warning("GradeJob %s attempt %s failed: %s", job_id, attempt_num, exc)
        return _record_job_failure(job_id, attempt_num, str(exc))
    except Exception as exc:  # noqa: BLE001
        logger.exception("GradeJob %s attempt %s unexpected error", job_id, attempt_num)
        return _record_job_failure(job_id, attempt_num, f"Unexpected grading error: {exc}")

    # Only treat LLM errors as retryable when a model was configured.
    # A missing OPENAI_API_KEY (resolved_model is None) is not an error.
    if resolved_model is not None:
        llm_err = _llm_error_from_result(result)
        if llm_err is not None:
            logger.warning("GradeJob %s attempt %s LLM error: %s", job_id, attempt_num, llm_err)
            return _record_job_failure(job_id, attempt_num, llm_err)

    return _record_job_success(job_id, submission_id, result)


def process_next_grade_job(model=None, use_default_model: bool = True) -> GradeJob | None:
    """Claim and process the oldest queued GradeJob, if any."""
    job_id = _next_queued_job_id()
    if job_id is None:
        return None
    return process_grade_job(job_id, model=model, use_default_model=use_default_model)


def recover_stale_running_jobs() -> int:
    """Re-queue any jobs left in 'running' state after a server restart."""
    now = utcnow()
    with Session(engine) as session:
        res = session.exec(
            update(GradeJob)
            .where(GradeJob.state == "running")
            .values(state="queued", updated_at=now)
        )
        session.commit()
        return int(res.rowcount or 0)


def _grading_worker_loop(worker_idx: int) -> None:
    logger.info("Grading worker %s started", worker_idx)
    while not _stop_event.is_set():
        job_id = _next_queued_job_id()
        if job_id is None:
            _wake_event.wait(timeout=0.5)
            _wake_event.clear()
            continue
        job = process_grade_job(job_id)
        if job is not None and job.state == "queued":
            # Short backoff before retrying a failed attempt in the background loop.
            _stop_event.wait(timeout=min(2.0 * max(1, job.attempts), 5.0))


def _sweep_loop() -> None:
    interval = settings.sweep_interval_seconds
    logger.info("Deadline sweep started (interval=%ss)", interval)
    while not _stop_event.is_set():
        try:
            sweep_expired_attempts()
        except Exception:  # noqa: BLE001
            logger.exception("Deadline sweep failed")
        _stop_event.wait(timeout=interval)


def start_background_workers() -> None:
    """Start grading worker threads and the deadline sweep thread once."""
    with _threads_lock:
        if _threads:
            return
        _stop_event.clear()
        _wake_event.clear()
        recover_stale_running_jobs()
        for i in range(settings.grading_workers):
            t = threading.Thread(
                target=_grading_worker_loop,
                args=(i + 1,),
                name=f"fairgrade-grader-{i + 1}",
                daemon=True,
            )
            t.start()
            _threads.append(t)
        sweep_t = threading.Thread(
            target=_sweep_loop,
            name="fairgrade-sweep",
            daemon=True,
        )
        sweep_t.start()
        _threads.append(sweep_t)


def stop_background_workers(timeout: float = 2.0) -> None:
    """Signal background threads to stop and wait briefly for them to exit."""
    with _threads_lock:
        if not _threads:
            return
        _stop_event.set()
        _wake_event.set()
        for t in _threads:
            t.join(timeout=timeout)
        _threads.clear()
