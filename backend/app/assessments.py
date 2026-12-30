"""Recruiter assessment management and candidate test-taking API routes."""
from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, delete, select

from .auth import get_current_user
from .db import get_session
from .grader.runners import RUNNERS
from .grader.sandbox import SandboxError, run_harness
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
    TestCase,
    User,
    as_utc,
    generate_invite_token,
    utcnow,
)
from .scoring import allocate_question_marks, resolve_effective_score
from .schemas import (
    AssessmentCreate,
    AssessmentDetail,
    AssessmentQuestionIn,
    AssessmentQuestionRead,
    AssessmentSummary,
    AssessmentUpdate,
    AttemptSummaryRead,
    CandidateAssessmentState,
    CandidateAttemptRead,
    CandidateBreakdownPart,
    CandidateDraftRead,
    CandidateQuestionRead,
    CandidateQuestionScore,
    CandidateSampleTest,
    CandidateScoreSummary,
    DraftSaveRequest,
    DraftSaveResponse,
    FinishAttemptRequest,
    FinishAttemptResponse,
    GradeJobRead,
    IntegrityEventRequest,
    InviteCreateRequest,
    InviteRead,
    RunSamplesRequest,
    SampleRunResult,
    StartAttemptRequest,
    SubmissionAdminRead,
    SubmitResponse,
)
from .workers import submit_unsubmitted_drafts, wake_grading_workers

router = APIRouter()

RUN_SAMPLES_LIMIT = 10
RUN_SAMPLES_WINDOW_S = 60.0
MAX_DRAFT_REVISIONS = 100
_sample_runs_lock = threading.Lock()
_sample_runs: dict[int, deque[float]] = defaultdict(deque)


def _upsert_draft_with_revision(
    session: Session,
    attempt_id: int,
    question_id: int,
    language: str,
    code: str,
    now: datetime,
) -> Draft:
    """Upsert Draft and append a DraftRevision only when code changed (capped at 100)."""
    draft = session.exec(
        select(Draft).where(Draft.attempt_id == attempt_id, Draft.question_id == question_id)
    ).first()
    code_changed = draft is None or draft.code != code
    if draft is None:
        draft = Draft(
            attempt_id=attempt_id,
            question_id=question_id,
            language=language,
            code=code,
            updated_at=now,
        )
    else:
        draft.language = language
        draft.code = code
        draft.updated_at = now
    session.add(draft)

    if code_changed:
        session.add(
            DraftRevision(
                attempt_id=attempt_id,
                question_id=question_id,
                language=language,
                code=code,
                saved_at=now,
            )
        )
        session.flush()
        overflow_ids = list(
            session.exec(
                select(DraftRevision.id)
                .where(
                    DraftRevision.attempt_id == attempt_id,
                    DraftRevision.question_id == question_id,
                )
                .order_by(DraftRevision.saved_at.desc(), DraftRevision.id.desc())
                .offset(MAX_DRAFT_REVISIONS)
            ).all()
        )
        if overflow_ids:
            session.exec(delete(DraftRevision).where(DraftRevision.id.in_(overflow_ids)))
    return draft


def reset_sample_rate_limits() -> None:
    """Clear in-memory Run samples rate limit buckets (used by tests)."""
    with _sample_runs_lock:
        _sample_runs.clear()


def _check_and_record_sample_run(attempt_id: int) -> int:
    now_mono = time.monotonic()
    cutoff = now_mono - RUN_SAMPLES_WINDOW_S
    with _sample_runs_lock:
        bucket = _sample_runs[attempt_id]
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        if len(bucket) >= RUN_SAMPLES_LIMIT:
            retry_after = max(1, int(RUN_SAMPLES_WINDOW_S - (now_mono - bucket[0])) + 1)
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS,
                f"Rate limit reached: max {RUN_SAMPLES_LIMIT} sample runs per minute.",
                headers={"Retry-After": str(retry_after)},
            )
        bucket.append(now_mono)
        return RUN_SAMPLES_LIMIT - len(bucket)


def _validate_languages(langs: list[str]) -> list[str]:
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in langs:
        lang = raw.strip().lower()
        if not lang:
            continue
        if lang not in RUNNERS:
            supported = ", ".join(sorted(RUNNERS))
            raise HTTPException(400, f"Unsupported language '{lang}'. Supported: {supported}")
        if lang not in seen:
            seen.add(lang)
            cleaned.append(lang)
    if not cleaned:
        raise HTTPException(400, "At least one allowed language is required")
    return cleaned


def _validate_window(opens_at: datetime | None, closes_at: datetime | None) -> None:
    o = as_utc(opens_at)
    c = as_utc(closes_at)
    if o is not None and c is not None and c <= o:
        raise HTTPException(400, "closes_at must be after opens_at")


def _get_owned_assessment(assessment_id: int, user: User, session: Session) -> Assessment:
    a = session.exec(
        select(Assessment).where(Assessment.id == assessment_id, Assessment.owner_id == user.id)
    ).first()
    if a is None:
        raise HTTPException(404, "Assessment not found")
    return a


def _replace_assessment_questions(
    assessment_id: int,
    items: list[AssessmentQuestionIn],
    user: User,
    session: Session,
) -> None:
    seen: set[int] = set()
    for item in items:
        if item.question_id in seen:
            raise HTTPException(400, f"Duplicate question id {item.question_id}")
        seen.add(item.question_id)
        q = session.exec(
            select(Question).where(
                Question.id == item.question_id,
                Question.owner_id == user.id,
            )
        ).first()
        if q is None:
            raise HTTPException(404, f"Question {item.question_id} not found")
        if q.status != "published":
            raise HTTPException(
                400,
                f"Question '{q.title}' is '{q.status}'. Only published questions can be added to an assessment.",
            )

    session.exec(delete(AssessmentQuestion).where(AssessmentQuestion.assessment_id == assessment_id))
    for idx, item in enumerate(items):
        session.add(
            AssessmentQuestion(
                assessment_id=assessment_id,
                question_id=item.question_id,
                order=item.order if item.order is not None else idx,
                points_weight=float(item.points_weight),
            )
        )


def _assessment_detail(a: Assessment, session: Session) -> AssessmentDetail:
    assert a.id is not None
    aq_rows = list(
        session.exec(
            select(AssessmentQuestion)
            .where(AssessmentQuestion.assessment_id == a.id)
            .order_by(AssessmentQuestion.order, AssessmentQuestion.id)
        ).all()
    )
    q_ids = [r.question_id for r in aq_rows]
    questions_by_id: dict[int, Question] = {}
    if q_ids:
        for q in session.exec(select(Question).where(Question.id.in_(q_ids))).all():
            if q.id is not None:
                questions_by_id[q.id] = q

    q_reads = [
        AssessmentQuestionRead(
            question_id=r.question_id,
            title=questions_by_id[r.question_id].title if r.question_id in questions_by_id else f"Question {r.question_id}",
            difficulty=questions_by_id[r.question_id].difficulty if r.question_id in questions_by_id else "",
            status=questions_by_id[r.question_id].status if r.question_id in questions_by_id else "",
            order=r.order,
            points_weight=r.points_weight,
        )
        for r in aq_rows
    ]

    invites = list(
        session.exec(
            select(Invite).where(Invite.assessment_id == a.id).order_by(Invite.id)
        ).all()
    )
    attempts = list(
        session.exec(
            select(Attempt).where(Attempt.assessment_id == a.id).order_by(Attempt.started_at.desc(), Attempt.id.desc())
        ).all()
    )
    attempt_by_invite = {att.invite_id: att for att in attempts}
    invite_by_id = {inv.id: inv for inv in invites if inv.id is not None}

    attempt_ids = [att.id for att in attempts if att.id is not None]
    subs_by_attempt: dict[int, list[Submission]] = defaultdict(list)
    jobs_by_sub: dict[int, GradeJob] = {}
    grades_by_sub: dict[int, Grade] = {}
    integrity_counts_by_attempt: dict[int, dict[str, int]] = defaultdict(dict)

    if attempt_ids:
        all_subs = list(
            session.exec(
                select(Submission)
                .where(Submission.attempt_id.in_(attempt_ids))
                .order_by(Submission.created_at, Submission.id)
            ).all()
        )
        sub_ids = [s.id for s in all_subs if s.id is not None]
        for s in all_subs:
            subs_by_attempt[s.attempt_id].append(s)
        if sub_ids:
            for j in session.exec(select(GradeJob).where(GradeJob.submission_id.in_(sub_ids))).all():
                jobs_by_sub[j.submission_id] = j
            for g in session.exec(
                select(Grade)
                .where(Grade.submission_id.in_(sub_ids))
                .order_by(Grade.created_at, Grade.id)
            ).all():
                grades_by_sub[g.submission_id] = g
        for row_aid, row_type, row_cnt in session.exec(
            select(IntegrityEvent.attempt_id, IntegrityEvent.event_type, func.count(IntegrityEvent.id))
            .where(IntegrityEvent.attempt_id.in_(attempt_ids))
            .group_by(IntegrityEvent.attempt_id, IntegrityEvent.event_type)
        ).all():
            integrity_counts_by_attempt[row_aid][row_type] = int(row_cnt)

    invite_reads = [
        InviteRead(
            id=inv.id,
            email=inv.email,
            label=inv.label,
            token=inv.token,
            used_at=as_utc(inv.used_at),
            attempt_status=attempt_by_invite[inv.id].status if inv.id in attempt_by_invite else None,
            candidate_name=attempt_by_invite[inv.id].candidate_name if inv.id in attempt_by_invite else None,
            created_at=as_utc(inv.created_at) or inv.created_at,
        )
        for inv in invites
        if inv.id is not None
    ]

    attempt_reads: list[AttemptSummaryRead] = []
    for att in attempts:
        if att.id is None:
            continue
        inv = invite_by_id.get(att.invite_id)
        sub_reads: list[SubmissionAdminRead] = []
        for s in subs_by_attempt.get(att.id, []):
            if s.id is None:
                continue
            j = jobs_by_sub.get(s.id)
            g = grades_by_sub.get(s.id)
            max_score = None
            if g is not None and isinstance(g.result_json, dict):
                raw_max = g.result_json.get("max_score")
                if raw_max is not None:
                    max_score = float(raw_max)
            sub_reads.append(
                SubmissionAdminRead(
                    id=s.id,
                    question_id=s.question_id,
                    question_title=questions_by_id[s.question_id].title if s.question_id in questions_by_id else f"Question {s.question_id}",
                    language=s.language,
                    source=s.source,
                    created_at=as_utc(s.created_at) or s.created_at,
                    job_id=j.id if j else None,
                    job_state=j.state if j else None,
                    job_attempts=j.attempts if j else None,
                    job_error=j.error if j else None,
                    score=g.score if g is not None else None,
                    max_score=max_score,
                )
            )
        attempt_reads.append(
            AttemptSummaryRead(
                id=att.id,
                invite_id=att.invite_id,
                invite_email=inv.email if inv else None,
                invite_label=inv.label if inv else None,
                candidate_name=att.candidate_name,
                status=att.status,
                started_at=as_utc(att.started_at) or att.started_at,
                deadline=as_utc(att.deadline) or att.deadline,
                submitted_at=as_utc(att.submitted_at),
                integrity_counts=dict(integrity_counts_by_attempt.get(att.id, {})),
                submissions=sub_reads,
            )
        )

    return AssessmentDetail(
        id=a.id,
        title=a.title,
        instructions=a.instructions,
        duration_minutes=a.duration_minutes,
        opens_at=as_utc(a.opens_at),
        closes_at=as_utc(a.closes_at),
        allowed_languages=list(a.allowed_languages or []),
        show_score_to_candidate=a.show_score_to_candidate,
        total_marks=float(a.total_marks),
        similarity_threshold=float(a.similarity_threshold),
        question_count=len(q_reads),
        invite_count=len(invite_reads),
        attempt_count=len(attempt_reads),
        created_at=as_utc(a.created_at) or a.created_at,
        updated_at=as_utc(a.updated_at) or a.updated_at,
        questions=q_reads,
        invites=invite_reads,
        attempts=attempt_reads,
    )


# --- recruiter endpoints ------------------------------------------------------

@router.get("/api/assessments", response_model=list[AssessmentSummary])
def list_assessments(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    items = list(
        session.exec(
            select(Assessment).where(Assessment.owner_id == user.id).order_by(Assessment.id.desc())
        ).all()
    )
    if not items:
        return []
    a_ids = [a.id for a in items if a.id is not None]
    q_counts = dict(
        session.exec(
            select(AssessmentQuestion.assessment_id, func.count(AssessmentQuestion.id))
            .where(AssessmentQuestion.assessment_id.in_(a_ids))
            .group_by(AssessmentQuestion.assessment_id)
        ).all()
    )
    inv_counts = dict(
        session.exec(
            select(Invite.assessment_id, func.count(Invite.id))
            .where(Invite.assessment_id.in_(a_ids))
            .group_by(Invite.assessment_id)
        ).all()
    )
    att_counts = dict(
        session.exec(
            select(Attempt.assessment_id, func.count(Attempt.id))
            .where(Attempt.assessment_id.in_(a_ids))
            .group_by(Attempt.assessment_id)
        ).all()
    )
    return [
        AssessmentSummary(
            id=a.id,
            title=a.title,
            duration_minutes=a.duration_minutes,
            opens_at=as_utc(a.opens_at),
            closes_at=as_utc(a.closes_at),
            allowed_languages=list(a.allowed_languages or []),
            show_score_to_candidate=a.show_score_to_candidate,
            total_marks=float(a.total_marks),
            similarity_threshold=float(a.similarity_threshold),
            question_count=int(q_counts.get(a.id, 0)),
            invite_count=int(inv_counts.get(a.id, 0)),
            attempt_count=int(att_counts.get(a.id, 0)),
            created_at=as_utc(a.created_at) or a.created_at,
            updated_at=as_utc(a.updated_at) or a.updated_at,
        )
        for a in items
        if a.id is not None
    ]


@router.post("/api/assessments", response_model=AssessmentDetail, status_code=status.HTTP_201_CREATED)
def create_assessment(
    req: AssessmentCreate,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    assert user.id is not None
    langs = _validate_languages(req.allowed_languages)
    _validate_window(req.opens_at, req.closes_at)
    now = utcnow()
    a = Assessment(
        owner_id=user.id,
        title=req.title.strip(),
        instructions=req.instructions,
        duration_minutes=req.duration_minutes,
        opens_at=as_utc(req.opens_at),
        closes_at=as_utc(req.closes_at),
        allowed_languages=langs,
        show_score_to_candidate=req.show_score_to_candidate,
        total_marks=float(req.total_marks),
        similarity_threshold=float(req.similarity_threshold),
        created_at=now,
        updated_at=now,
    )
    session.add(a)
    session.flush()
    assert a.id is not None
    if req.questions:
        _replace_assessment_questions(a.id, req.questions, user, session)
    session.commit()
    session.refresh(a)
    return _assessment_detail(a, session)


@router.get("/api/assessments/{assessment_id}", response_model=AssessmentDetail)
def get_assessment(
    assessment_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    a = _get_owned_assessment(assessment_id, user, session)
    return _assessment_detail(a, session)


@router.patch("/api/assessments/{assessment_id}", response_model=AssessmentDetail)
def update_assessment(
    assessment_id: int,
    req: AssessmentUpdate,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    a = _get_owned_assessment(assessment_id, user, session)
    assert a.id is not None
    data = req.model_dump(exclude_unset=True)
    if "allowed_languages" in data and data["allowed_languages"] is not None:
        data["allowed_languages"] = _validate_languages(data["allowed_languages"])
    new_opens = as_utc(data["opens_at"]) if "opens_at" in data else as_utc(a.opens_at)
    new_closes = as_utc(data["closes_at"]) if "closes_at" in data else as_utc(a.closes_at)
    _validate_window(new_opens, new_closes)

    questions_in = req.questions if "questions" in data else None
    data.pop("questions", None)
    if "opens_at" in data:
        data["opens_at"] = new_opens
    if "closes_at" in data:
        data["closes_at"] = new_closes
    if "title" in data and data["title"] is not None:
        data["title"] = data["title"].strip()

    for key, val in data.items():
        setattr(a, key, val)
    if questions_in is not None:
        _replace_assessment_questions(a.id, questions_in, user, session)
    a.updated_at = utcnow()
    session.add(a)
    session.commit()
    session.refresh(a)
    return _assessment_detail(a, session)


@router.post("/api/assessments/{assessment_id}/close", response_model=AssessmentDetail)
def close_assessment_early(
    assessment_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """Stop new attempts by capping closes_at at now without shortening active deadlines."""
    a = _get_owned_assessment(assessment_id, user, session)
    now = utcnow()
    existing_closes = as_utc(a.closes_at)
    if existing_closes is None or existing_closes > now:
        a.closes_at = now
    a.updated_at = now
    session.add(a)
    session.commit()
    session.refresh(a)
    return _assessment_detail(a, session)


@router.post("/api/assessments/{assessment_id}/invites", response_model=list[InviteRead], status_code=status.HTTP_201_CREATED)
def create_invites(
    assessment_id: int,
    req: InviteCreateRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    a = _get_owned_assessment(assessment_id, user, session)
    assert a.id is not None
    emails = [e.strip() for e in req.emails if e.strip()]
    if not emails and req.count <= 0:
        raise HTTPException(400, "Provide emails or a positive link count")

    now = utcnow()
    created: list[Invite] = []
    for email in emails:
        inv = Invite(
            assessment_id=a.id,
            email=email,
            label=None,
            token=generate_invite_token(),
            created_at=now,
        )
        session.add(inv)
        created.append(inv)

    prefix = req.label_prefix.strip() or "Candidate"
    for idx in range(req.count):
        inv = Invite(
            assessment_id=a.id,
            email=None,
            label=f"{prefix} {idx + 1}",
            token=generate_invite_token(),
            created_at=now,
        )
        session.add(inv)
        created.append(inv)

    session.commit()
    for inv in created:
        session.refresh(inv)
    return [
        InviteRead(
            id=inv.id,
            email=inv.email,
            label=inv.label,
            token=inv.token,
            used_at=None,
            attempt_status=None,
            candidate_name=None,
            created_at=as_utc(inv.created_at) or inv.created_at,
        )
        for inv in created
        if inv.id is not None
    ]


@router.post("/api/grade-jobs/{job_id}/retry", response_model=GradeJobRead)
def retry_grade_job(
    job_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    job = session.get(GradeJob, job_id)
    if job is None:
        raise HTTPException(404, "Grade job not found")
    sub = session.get(Submission, job.submission_id)
    if sub is None:
        raise HTTPException(404, "Grade job not found")
    att = session.get(Attempt, sub.attempt_id)
    if att is None:
        raise HTTPException(404, "Grade job not found")
    a = session.get(Assessment, att.assessment_id)
    if a is None or a.owner_id != user.id:
        raise HTTPException(404, "Grade job not found")
    if job.state != "failed":
        raise HTTPException(409, f"Only failed jobs can be retried (current state: '{job.state}')")
    job.state = "queued"
    job.attempts = 0
    job.error = None
    job.updated_at = utcnow()
    session.add(job)
    session.commit()
    session.refresh(job)
    wake_grading_workers()
    assert job.id is not None
    return GradeJobRead(
        id=job.id,
        submission_id=job.submission_id,
        state=job.state,
        attempts=job.attempts,
        error=job.error,
        updated_at=as_utc(job.updated_at) or job.updated_at,
    )


# --- candidate helpers --------------------------------------------------------

def _resolve_invite(token: str, session: Session) -> tuple[Invite, Assessment, Attempt | None]:
    inv = session.exec(select(Invite).where(Invite.token == token)).first()
    if inv is None or inv.id is None:
        raise HTTPException(404, "Invite link not found")
    a = session.get(Assessment, inv.assessment_id)
    if a is None:
        raise HTTPException(404, "Assessment not found")
    att = session.exec(select(Attempt).where(Attempt.invite_id == inv.id)).first()
    return inv, a, att


def _require_active_attempt(token: str, session: Session) -> tuple[Invite, Assessment, Attempt]:
    inv, a, att = _resolve_invite(token, session)
    if att is None or att.id is None:
        raise HTTPException(409, "Attempt has not started yet")
    if att.status != "in_progress":
        raise HTTPException(409, "This attempt is already finished")
    now = utcnow()
    deadline = as_utc(att.deadline)
    if deadline is not None and now > deadline:
        raise HTTPException(403, "The deadline for this attempt has passed")
    return inv, a, att


def _require_allowed_language(language: str, assessment: Assessment) -> str:
    lang = language.strip().lower()
    allowed = [x.lower() for x in (assessment.allowed_languages or [])]
    if lang not in allowed or lang not in RUNNERS:
        raise HTTPException(400, f"Language '{lang}' is not allowed for this assessment")
    return lang


def _require_assessment_question(assessment_id: int, question_id: int, session: Session) -> Question:
    aq = session.exec(
        select(AssessmentQuestion).where(
            AssessmentQuestion.assessment_id == assessment_id,
            AssessmentQuestion.question_id == question_id,
        )
    ).first()
    if aq is None:
        raise HTTPException(404, "Question not found in this assessment")
    q = session.get(Question, question_id)
    if q is None:
        raise HTTPException(404, "Question not found")
    return q


def _require_unlocked_question(attempt_id: int, question_id: int, session: Session) -> None:
    existing = session.exec(
        select(Submission).where(
            Submission.attempt_id == attempt_id,
            Submission.question_id == question_id,
        )
    ).first()
    if existing is not None:
        raise HTTPException(409, "This question has already been submitted and is locked")


def _build_candidate_state(
    inv: Invite,
    a: Assessment,
    att: Attempt | None,
    session: Session,
) -> CandidateAssessmentState:
    assert a.id is not None
    now = utcnow()
    opens_at = as_utc(a.opens_at)
    closes_at = as_utc(a.closes_at)

    if att is not None:
        availability = "used"
    elif opens_at is not None and now < opens_at:
        availability = "not_open_yet"
    elif closes_at is not None and now >= closes_at:
        availability = "closed"
    else:
        availability = "open"

    if att is None or att.id is None:
        return CandidateAssessmentState(
            title=a.title,
            instructions=a.instructions,
            duration_minutes=a.duration_minutes,
            opens_at=opens_at,
            closes_at=closes_at,
            allowed_languages=list(a.allowed_languages or []),
            show_score_to_candidate=a.show_score_to_candidate,
            server_now=now,
            availability=availability,
        )

    aq_rows = list(
        session.exec(
            select(AssessmentQuestion)
            .where(AssessmentQuestion.assessment_id == a.id)
            .order_by(AssessmentQuestion.order, AssessmentQuestion.id)
        ).all()
    )
    q_ids = [r.question_id for r in aq_rows]
    questions_by_id: dict[int, Question] = {}
    samples_by_q: dict[int, list[CandidateSampleTest]] = defaultdict(list)
    if q_ids:
        for q in session.exec(select(Question).where(Question.id.in_(q_ids))).all():
            if q.id is not None:
                questions_by_id[q.id] = q
        # ONLY sample tests are ever queried for candidate views.
        for tc in session.exec(
            select(TestCase)
            .where(TestCase.question_id.in_(q_ids), TestCase.is_sample == True)  # noqa: E712
            .order_by(TestCase.order, TestCase.id)
        ).all():
            samples_by_q[tc.question_id].append(
                CandidateSampleTest(input_text=tc.input_text, expected_output=tc.expected_output)
            )

    drafts = list(session.exec(select(Draft).where(Draft.attempt_id == att.id)).all())
    drafts_by_q = {d.question_id: d for d in drafts}

    subs = list(session.exec(select(Submission).where(Submission.attempt_id == att.id)).all())
    subs_by_q = {s.question_id: s for s in subs}

    q_reads: list[CandidateQuestionRead] = []
    for aq in aq_rows:
        q = questions_by_id.get(aq.question_id)
        if q is None:
            continue
        sub = subs_by_q.get(aq.question_id)
        draft = drafts_by_q.get(aq.question_id)
        if sub is not None:
            q_status = "submitted"
            sub_at = as_utc(sub.created_at)
        elif draft is not None and draft.code.strip():
            q_status = "draft"
            sub_at = None
        else:
            q_status = "not_started"
            sub_at = None
        q_reads.append(
            CandidateQuestionRead(
                id=aq.question_id,
                title=q.title,
                difficulty=q.difficulty,
                statement=q.statement,
                input_format=q.input_format,
                output_format=q.output_format,
                constraints=q.constraints,
                starter=q.starter,
                order=aq.order,
                points_weight=aq.points_weight,
                sample_tests=samples_by_q.get(aq.question_id, []),
                status=q_status,
                submitted_at=sub_at,
            )
        )

    draft_reads = [
        CandidateDraftRead(
            question_id=d.question_id,
            language=d.language,
            code=d.code,
            updated_at=as_utc(d.updated_at) or d.updated_at,
        )
        for d in drafts
    ]

    score_summary: CandidateScoreSummary | None = None
    if a.show_score_to_candidate and att.status in ("submitted", "expired"):
        sub_ids = [s.id for s in subs if s.id is not None]
        jobs_by_sub: dict[int, GradeJob] = {}
        grades_by_sub: dict[int, Grade] = {}
        audits_by_sub: dict[int, list[AuditLog]] = defaultdict(list)
        if sub_ids:
            for j in session.exec(select(GradeJob).where(GradeJob.submission_id.in_(sub_ids))).all():
                jobs_by_sub[j.submission_id] = j
            for g in session.exec(
                select(Grade)
                .where(Grade.submission_id.in_(sub_ids))
                .order_by(Grade.created_at, Grade.id)
            ).all():
                grades_by_sub[g.submission_id] = g
            for aud in session.exec(
                select(AuditLog)
                .where(AuditLog.submission_id.in_(sub_ids))
                .order_by(AuditLog.created_at, AuditLog.id)
            ).all():
                if aud.submission_id is not None:
                    audits_by_sub[aud.submission_id].append(aud)

        alloc = allocate_question_marks(float(a.total_marks), aq_rows)
        total_score = 0.0
        total_weighted = 0.0
        max_weighted = 0.0
        grading_complete = True
        q_scores: list[CandidateQuestionScore] = []

        for aq in aq_rows:
            q = questions_by_id.get(aq.question_id)
            if q is None:
                continue
            q_max_marks = alloc.get(aq.question_id, 0.0)
            max_weighted += aq.points_weight
            sub = subs_by_q.get(aq.question_id)
            if sub is None or sub.id is None:
                q_scores.append(
                    CandidateQuestionScore(
                        question_id=aq.question_id,
                        title=q.title,
                        points_weight=aq.points_weight,
                        max_marks=q_max_marks,
                        job_state="not_submitted",
                    )
                )
                continue
            j = jobs_by_sub.get(sub.id)
            g = grades_by_sub.get(sub.id)
            eff_score, _auto_score, active_ov = resolve_effective_score(
                g, audits_by_sub.get(sub.id, []), q_max_marks
            )
            job_state = j.state if j is not None else "queued"
            if job_state in ("queued", "running"):
                grading_complete = False
            if eff_score is not None:
                total_score += eff_score
                if q_max_marks > 0:
                    total_weighted += (eff_score / q_max_marks) * aq.points_weight
                safe_breakdown = None
                verdict = None
                if g is not None and isinstance(g.result_json, dict):
                    rj = g.result_json
                    verdict = str(rj.get("verdict", ""))
                    raw_breakdown = rj.get("breakdown") or {}
                    safe_breakdown = {
                        k: CandidateBreakdownPart(
                            score=v.get("score"),
                            max=v.get("max"),
                            detail=str(v.get("detail", "")),
                        )
                        for k, v in raw_breakdown.items()
                        if isinstance(v, dict)
                    }
                q_scores.append(
                    CandidateQuestionScore(
                        question_id=aq.question_id,
                        title=q.title,
                        points_weight=aq.points_weight,
                        max_marks=q_max_marks,
                        job_state=job_state,
                        score=eff_score,
                        max_score=q_max_marks,
                        overridden=active_ov is not None,
                        verdict=verdict,
                        breakdown=safe_breakdown,
                    )
                )
            else:
                q_scores.append(
                    CandidateQuestionScore(
                        question_id=aq.question_id,
                        title=q.title,
                        points_weight=aq.points_weight,
                        max_marks=q_max_marks,
                        job_state=job_state,
                    )
                )

        score_summary = CandidateScoreSummary(
            total_score=round(total_score, 2),
            total_marks=round(float(a.total_marks), 2),
            total_weighted=round(total_weighted, 2),
            max_weighted=round(max_weighted, 2),
            grading_complete=grading_complete,
            questions=q_scores,
        )

    return CandidateAssessmentState(
        title=a.title,
        instructions=a.instructions,
        duration_minutes=a.duration_minutes,
        opens_at=opens_at,
        closes_at=closes_at,
        allowed_languages=list(a.allowed_languages or []),
        show_score_to_candidate=a.show_score_to_candidate,
        server_now=now,
        availability=availability,
        attempt=CandidateAttemptRead(
            candidate_name=att.candidate_name,
            started_at=as_utc(att.started_at) or att.started_at,
            deadline=as_utc(att.deadline) or att.deadline,
            submitted_at=as_utc(att.submitted_at),
            status=att.status,
        ),
        questions=q_reads,
        drafts=draft_reads,
        score_summary=score_summary,
    )


# --- candidate endpoints (no account; strictly scoped to invite token) --------

@router.get("/api/t/{token}", response_model=CandidateAssessmentState)
def get_candidate_view(token: str, session: Session = Depends(get_session)):
    inv, a, att = _resolve_invite(token, session)
    return _build_candidate_state(inv, a, att, session)


@router.post("/api/t/{token}/start", response_model=CandidateAssessmentState, status_code=status.HTTP_201_CREATED)
def start_attempt(
    token: str,
    req: StartAttemptRequest,
    session: Session = Depends(get_session),
):
    inv, a, existing = _resolve_invite(token, session)
    assert inv.id is not None and a.id is not None
    if existing is not None or inv.used_at is not None:
        raise HTTPException(409, "This invite link has already been used")

    now = utcnow()
    opens_at = as_utc(a.opens_at)
    closes_at = as_utc(a.closes_at)
    if opens_at is not None and now < opens_at:
        raise HTTPException(403, "This assessment is not open yet")
    if closes_at is not None and now >= closes_at:
        raise HTTPException(403, "This assessment is closed")

    name = req.candidate_name.strip()
    if not name:
        raise HTTPException(400, "Candidate name is required")

    deadline = now + timedelta(minutes=a.duration_minutes)
    if closes_at is not None and closes_at < deadline:
        deadline = closes_at

    att = Attempt(
        invite_id=inv.id,
        assessment_id=a.id,
        candidate_name=name,
        started_at=now,
        deadline=deadline,
        status="in_progress",
    )
    inv.used_at = now
    session.add(att)
    session.add(inv)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise HTTPException(409, "This invite link has already been used")
    session.refresh(att)
    session.refresh(inv)
    return _build_candidate_state(inv, a, att, session)


@router.put("/api/t/{token}/drafts/{question_id}", response_model=DraftSaveResponse)
def save_draft(
    token: str,
    question_id: int,
    req: DraftSaveRequest,
    session: Session = Depends(get_session),
):
    _inv, a, att = _require_active_attempt(token, session)
    assert a.id is not None and att.id is not None
    _require_assessment_question(a.id, question_id, session)
    _require_unlocked_question(att.id, question_id, session)
    lang = _require_allowed_language(req.language, a)

    now = utcnow()
    draft = _upsert_draft_with_revision(session, att.id, question_id, lang, req.code, now)
    session.commit()
    session.refresh(draft)
    return DraftSaveResponse(
        question_id=draft.question_id,
        language=draft.language,
        updated_at=as_utc(draft.updated_at) or draft.updated_at,
    )


@router.post("/api/t/{token}/questions/{question_id}/run-samples", response_model=SampleRunResult)
def run_samples(
    token: str,
    question_id: int,
    req: RunSamplesRequest,
    session: Session = Depends(get_session),
):
    _inv, a, att = _require_active_attempt(token, session)
    assert a.id is not None and att.id is not None
    q = _require_assessment_question(a.id, question_id, session)
    _require_unlocked_question(att.id, question_id, session)
    lang = _require_allowed_language(req.language, a)

    if not req.code.strip():
        raise HTTPException(400, "Code is empty")

    remaining = _check_and_record_sample_run(att.id)

    # Load ONLY sample tests; hidden tests never enter the harness job.
    sample_tests = list(
        session.exec(
            select(TestCase)
            .where(TestCase.question_id == question_id, TestCase.is_sample == True)  # noqa: E712
            .order_by(TestCase.order, TestCase.id)
        ).all()
    )
    job = {
        "language": lang,
        "checker": q.checker_kind,
        "tests": [
            {"name": f"sample {idx + 1}", "input": tc.input_text, "expected": tc.expected_output}
            for idx, tc in enumerate(sample_tests)
        ],
        "test_timeout": 5.0,
        # > 1.0 guarantees measure_growth never runs during Run samples.
        "growth_min_pass_ratio": 2.0,
    }
    if q.custom_checker:
        job["check_source"] = q.custom_checker

    try:
        report = run_harness(req.code, job)
    except SandboxError as exc:
        raise HTTPException(503, str(exc))

    safe_tests = [
        {
            "name": t.get("name"),
            "input": t.get("input"),
            "expected": t.get("expected"),
            "passed": bool(t.get("passed")),
            "got": t.get("got"),
            "error": t.get("error"),
            "ms": t.get("ms"),
        }
        for t in (report.get("tests") or [])
    ]
    return SampleRunResult(
        tests=safe_tests,
        fatal=report.get("fatal"),
        sandbox=str(report.get("sandbox", "unknown")),
        remaining_runs_in_window=remaining,
    )


@router.post("/api/t/{token}/questions/{question_id}/submit", response_model=SubmitResponse, status_code=status.HTTP_202_ACCEPTED)
def submit_question(
    token: str,
    question_id: int,
    req: DraftSaveRequest,
    session: Session = Depends(get_session),
):
    _inv, a, att = _require_active_attempt(token, session)
    assert a.id is not None and att.id is not None
    _require_assessment_question(a.id, question_id, session)
    _require_unlocked_question(att.id, question_id, session)
    lang = _require_allowed_language(req.language, a)

    now = utcnow()
    # Keep Draft (and DraftRevision) in sync with the submitted code.
    _upsert_draft_with_revision(session, att.id, question_id, lang, req.code, now)

    sub = Submission(
        attempt_id=att.id,
        question_id=question_id,
        language=lang,
        code=req.code,
        source="manual",
        created_at=now,
    )
    session.add(sub)
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        raise HTTPException(409, "This question has already been submitted and is locked")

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
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise HTTPException(409, "This question has already been submitted and is locked")

    wake_grading_workers()
    return SubmitResponse(
        submission_id=sub.id,
        question_id=sub.question_id,
        created_at=now,
        job_state="queued",
    )


@router.post("/api/t/{token}/finish", response_model=FinishAttemptResponse)
def finish_attempt(
    token: str,
    req: FinishAttemptRequest | None = None,
    session: Session = Depends(get_session),
):
    _inv, a, att = _require_active_attempt(token, session)
    assert a.id is not None and att.id is not None
    now = utcnow()

    if req and req.drafts:
        submitted_qids = set(
            session.exec(
                select(Submission.question_id).where(Submission.attempt_id == att.id)
            ).all()
        )
        assessment_qids = set(
            session.exec(
                select(AssessmentQuestion.question_id).where(AssessmentQuestion.assessment_id == a.id)
            ).all()
        )
        for item in req.drafts:
            if item.question_id not in assessment_qids or item.question_id in submitted_qids:
                continue
            lang = _require_allowed_language(item.language, a)
            _upsert_draft_with_revision(session, att.id, item.question_id, lang, item.code, now)
        session.flush()

    jobs = submit_unsubmitted_drafts(session, att, source="finish", now=now)
    att.status = "submitted"
    att.submitted_at = now
    session.add(att)
    session.commit()

    if jobs:
        wake_grading_workers()

    return FinishAttemptResponse(
        status=att.status,
        submitted_at=now,
        queued_submissions=len(jobs),
    )


@router.post("/api/t/{token}/integrity", status_code=status.HTTP_204_NO_CONTENT)
def log_integrity_event(
    token: str,
    req: IntegrityEventRequest,
    session: Session = Depends(get_session),
):
    """Log a candidate activity signal with server timestamp. Never affects scores."""
    _inv, _a, att = _require_active_attempt(token, session)
    assert att.id is not None
    event = IntegrityEvent(
        attempt_id=att.id,
        event_type=req.event_type,
        char_count=req.char_count,
        occurred_at=utcnow(),
        client_timestamp=as_utc(req.client_timestamp),
    )
    session.add(event)
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
