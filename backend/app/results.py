"""Recruiter results dashboard, candidate detail, regrade, overrides, similarity, and CSV export."""
from __future__ import annotations

import csv
import io
from collections import defaultdict

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlmodel import Session, select

from .auth import get_current_user
from .db import get_session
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
    as_utc,
    utcnow,
)
from .schemas import (
    AssessmentResultsResponse,
    AttemptDetailResponse,
    AttemptQuestionDetailRead,
    AuditLogRead,
    DraftRevisionRead,
    GradeHistoryRead,
    GradeJobRead,
    HistogramBin,
    IntegrityEventDetailRead,
    OverrideRequest,
    RegradeRequest,
    ResultsAttemptRow,
    ResultsQuestionMeta,
    ResultsQuestionScore,
    SimilarityPairRead,
)
from .scoring import allocate_question_marks, fmt_mark, grade_marks, resolve_effective_score
from .similarity import find_similar_pairs
from .workers import wake_grading_workers

router = APIRouter()

_FORMULA_PREFIXES = ("=", "+", "-", "@")


def csv_safe_cell(value) -> str:
    """Neutralize spreadsheet formula injection in string cells."""
    if value is None:
        return ""
    if isinstance(value, (int, float)):
        return str(value)
    text = str(value)
    if text and text[0] in _FORMULA_PREFIXES:
        return "'" + text
    return text


def _get_owned_assessment(assessment_id: int, user: User, session: Session) -> Assessment:
    a = session.exec(
        select(Assessment).where(Assessment.id == assessment_id, Assessment.owner_id == user.id)
    ).first()
    if a is None:
        raise HTTPException(404, "Assessment not found")
    return a


def _load_assessment_context(a: Assessment, session: Session):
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
    alloc = allocate_question_marks(float(a.total_marks), aq_rows)
    return aq_rows, questions_by_id, alloc


def _compute_similarity_pairs(
    a: Assessment,
    aq_rows: list[AssessmentQuestion],
    questions_by_id: dict[int, Question],
    attempts: list[Attempt],
    subs_by_q: dict[int, list[Submission]],
) -> list[SimilarityPairRead]:
    attempt_name = {att.id: att.candidate_name for att in attempts if att.id is not None}
    threshold = float(a.similarity_threshold)
    all_pairs: list[SimilarityPairRead] = []
    for aq in aq_rows:
        q = questions_by_id.get(aq.question_id)
        if q is None:
            continue
        q_subs = subs_by_q.get(aq.question_id, [])
        if len(q_subs) < 2:
            continue
        prepared = [
            {
                "submission_id": s.id,
                "attempt_id": s.attempt_id,
                "candidate_name": attempt_name.get(s.attempt_id, f"Attempt #{s.attempt_id}"),
                "question_id": aq.question_id,
                "question_title": q.title,
                "language": s.language,
                "code": s.code,
            }
            for s in q_subs
            if s.id is not None
        ]
        pairs = find_similar_pairs(
            prepared,
            starter_code=q.starter or "",
            reference_code=q.reference_solution or "",
            threshold=threshold,
            reference_language=q.reference_language or "python",
        )
        all_pairs.extend(SimilarityPairRead(**p) for p in pairs)
    all_pairs.sort(key=lambda p: p.similarity, reverse=True)
    return all_pairs


def _build_histogram(scores: list[float], total_marks: float, bins: int = 10) -> list[HistogramBin]:
    tm = max(1.0, float(total_marks))
    width = tm / bins
    counts = [0] * bins
    for s in scores:
        clamped = max(0.0, min(tm, float(s)))
        idx = int(clamped / width) if width > 0 else 0
        if idx >= bins:
            idx = bins - 1
        counts[idx] += 1
    out: list[HistogramBin] = []
    for i in range(bins):
        lo = round(i * width, 2)
        hi = round((i + 1) * width, 2)
        out.append(
            HistogramBin(
                label=f"{fmt_mark(lo)}–{fmt_mark(hi)}",
                min_score=lo,
                max_score=hi,
                count=counts[i],
            )
        )
    return out


def _time_used_seconds(att: Attempt) -> int | None:
    start = as_utc(att.started_at)
    end = as_utc(att.submitted_at)
    if start is None or end is None:
        return None
    return max(0, int((end - start).total_seconds()))


def _load_results_bundle(a: Assessment, session: Session):
    assert a.id is not None
    aq_rows, questions_by_id, alloc = _load_assessment_context(a, session)
    invites = list(session.exec(select(Invite).where(Invite.assessment_id == a.id)).all())
    invite_by_id = {inv.id: inv for inv in invites if inv.id is not None}

    attempts = list(
        session.exec(
            select(Attempt)
            .where(Attempt.assessment_id == a.id)
            .order_by(Attempt.started_at.desc(), Attempt.id.desc())
        ).all()
    )
    attempt_ids = [att.id for att in attempts if att.id is not None]

    subs_by_attempt: dict[int, list[Submission]] = defaultdict(list)
    subs_by_q: dict[int, list[Submission]] = defaultdict(list)
    jobs_by_sub: dict[int, GradeJob] = {}
    grades_by_sub: dict[int, list[Grade]] = defaultdict(list)
    audits_by_sub: dict[int, list[AuditLog]] = defaultdict(list)
    integrity_counts_by_att: dict[int, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    actors_by_id: dict[int, User] = {}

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
            subs_by_q[s.question_id].append(s)
        if sub_ids:
            for j in session.exec(select(GradeJob).where(GradeJob.submission_id.in_(sub_ids))).all():
                jobs_by_sub[j.submission_id] = j
            for g in session.exec(
                select(Grade)
                .where(Grade.submission_id.in_(sub_ids))
                .order_by(Grade.created_at.desc(), Grade.id.desc())
            ).all():
                grades_by_sub[g.submission_id].append(g)
            all_audits = list(
                session.exec(
                    select(AuditLog)
                    .where(AuditLog.submission_id.in_(sub_ids))
                    .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
                ).all()
            )
            actor_ids = {aud.actor_id for aud in all_audits}
            if actor_ids:
                for u in session.exec(select(User).where(User.id.in_(actor_ids))).all():
                    if u.id is not None:
                        actors_by_id[u.id] = u
            for aud in all_audits:
                if aud.submission_id is not None:
                    audits_by_sub[aud.submission_id].append(aud)

        for ev in session.exec(
            select(IntegrityEvent).where(IntegrityEvent.attempt_id.in_(attempt_ids))
        ).all():
            integrity_counts_by_att[ev.attempt_id][ev.event_type] += 1

    similar_pairs = _compute_similarity_pairs(a, aq_rows, questions_by_id, attempts, subs_by_q)
    sim_by_attempt: dict[int, list[SimilarityPairRead]] = defaultdict(list)
    for pair in similar_pairs:
        sim_by_attempt[pair.attempt_a_id].append(pair)
        sim_by_attempt[pair.attempt_b_id].append(pair)

    rows: list[ResultsAttemptRow] = []
    for att in attempts:
        if att.id is None:
            continue
        inv = invite_by_id.get(att.invite_id)
        sub_by_q = {s.question_id: s for s in subs_by_attempt.get(att.id, [])}
        q_scores: list[ResultsQuestionScore] = []
        total_score = 0.0
        has_any_score = False
        grading_complete = True

        for aq in aq_rows:
            q = questions_by_id.get(aq.question_id)
            q_title = q.title if q else f"Question {aq.question_id}"
            q_max = alloc.get(aq.question_id, 0.0)
            sub = sub_by_q.get(aq.question_id)
            if sub is None or sub.id is None:
                q_scores.append(
                    ResultsQuestionScore(
                        question_id=aq.question_id,
                        title=q_title,
                        job_state="not_submitted",
                        max_marks=q_max,
                    )
                )
                continue

            j = jobs_by_sub.get(sub.id)
            g_list = grades_by_sub.get(sub.id, [])
            latest_g = g_list[0] if g_list else None
            aud_list = audits_by_sub.get(sub.id, [])
            eff_score, auto_score, ov = resolve_effective_score(latest_g, aud_list, q_max)
            j_state = j.state if j is not None else "queued"
            if j_state in ("queued", "running"):
                grading_complete = False
            if eff_score is not None:
                total_score += eff_score
                has_any_score = True
            actor = actors_by_id.get(ov.actor_id) if ov else None
            q_scores.append(
                ResultsQuestionScore(
                    question_id=aq.question_id,
                    title=q_title,
                    submission_id=sub.id,
                    job_id=j.id if j else None,
                    job_state=j_state,
                    job_attempts=j.attempts if j else None,
                    job_error=j.error if j else None,
                    score=eff_score,
                    auto_score=auto_score,
                    max_marks=q_max,
                    overridden=ov is not None,
                    override_reason=ov.reason if ov else None,
                    override_by=actor.name if actor else None,
                    override_at=as_utc(ov.created_at) if ov else None,
                    grade_count=len(g_list),
                )
            )

        att_sim = sim_by_attempt.get(att.id, [])
        icounts = dict(integrity_counts_by_att.get(att.id, {}))
        rows.append(
            ResultsAttemptRow(
                attempt_id=att.id,
                candidate_name=att.candidate_name,
                invite_email=inv.email if inv else None,
                invite_label=inv.label if inv else None,
                status=att.status,
                started_at=as_utc(att.started_at) or att.started_at,
                deadline=as_utc(att.deadline) or att.deadline,
                submitted_at=as_utc(att.submitted_at),
                time_used_seconds=_time_used_seconds(att),
                total_score=round(total_score, 2) if has_any_score else None,
                total_marks=round(float(a.total_marks), 2),
                grading_complete=grading_complete,
                question_scores=q_scores,
                integrity_event_count=sum(icounts.values()),
                integrity_counts=icounts,
                similar_flag=len(att_sim) > 0,
                max_similarity=max((p.similarity for p in att_sim), default=None),
                similar_count=len(att_sim),
            )
        )

    q_meta = [
        ResultsQuestionMeta(
            question_id=aq.question_id,
            title=questions_by_id[aq.question_id].title if aq.question_id in questions_by_id else f"Question {aq.question_id}",
            difficulty=questions_by_id[aq.question_id].difficulty if aq.question_id in questions_by_id else "",
            order=aq.order,
            points_weight=aq.points_weight,
            max_marks=alloc.get(aq.question_id, 0.0),
        )
        for aq in aq_rows
    ]
    return q_meta, rows, similar_pairs, attempts, subs_by_q, aq_rows, questions_by_id, alloc


def _audit_read(aud: AuditLog, actors: dict[int, User]) -> AuditLogRead:
    assert aud.id is not None
    actor = actors.get(aud.actor_id)
    return AuditLogRead(
        id=aud.id,
        action=aud.action,
        actor_name=actor.name if actor else f"User #{aud.actor_id}",
        actor_email=actor.email if actor else "",
        original_score=aud.original_score,
        new_score=aud.new_score,
        max_score=aud.max_score,
        reason=aud.reason,
        created_at=as_utc(aud.created_at) or aud.created_at,
    )


def _resolve_owned_submission(
    submission_id: int,
    user: User,
    session: Session,
) -> tuple[Submission, Attempt, Assessment, float]:
    sub = session.get(Submission, submission_id)
    if sub is None or sub.id is None:
        raise HTTPException(404, "Submission not found")
    att = session.get(Attempt, sub.attempt_id)
    if att is None:
        raise HTTPException(404, "Submission not found")
    a = session.get(Assessment, att.assessment_id)
    if a is None or a.owner_id != user.id:
        raise HTTPException(404, "Submission not found")
    aq_rows = list(
        session.exec(
            select(AssessmentQuestion)
            .where(AssessmentQuestion.assessment_id == a.id)
            .order_by(AssessmentQuestion.order, AssessmentQuestion.id)
        ).all()
    )
    alloc = allocate_question_marks(float(a.total_marks), aq_rows)
    q_max = alloc.get(sub.question_id, float(a.total_marks))
    return sub, att, a, q_max


# --- routes -------------------------------------------------------------------

@router.get("/api/assessments/{assessment_id}/results", response_model=AssessmentResultsResponse)
def get_assessment_results(
    assessment_id: int,
    status_filter: str | None = Query(default=None, alias="status"),
    q: str | None = Query(default=None),
    sort: str = Query(default="score_desc"),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    a = _get_owned_assessment(assessment_id, user, session)
    assert a.id is not None
    q_meta, rows, similar_pairs, *_ = _load_results_bundle(a, session)

    histogram = _build_histogram(
        [r.total_score for r in rows if r.total_score is not None],
        float(a.total_marks),
    )

    filtered = rows
    if status_filter and status_filter != "all":
        filtered = [r for r in filtered if r.status == status_filter]
    if q and q.strip():
        needle = q.strip().lower()
        filtered = [
            r for r in filtered
            if needle in r.candidate_name.lower()
            or needle in (r.invite_email or "").lower()
            or needle in (r.invite_label or "").lower()
        ]

    if sort == "score_asc":
        filtered.sort(key=lambda r: (r.total_score is None, r.total_score if r.total_score is not None else 0.0))
    elif sort == "name":
        filtered.sort(key=lambda r: r.candidate_name.lower())
    elif sort == "time_asc":
        filtered.sort(key=lambda r: (r.time_used_seconds is None, r.time_used_seconds if r.time_used_seconds is not None else 0))
    elif sort == "time_desc":
        filtered.sort(key=lambda r: (r.time_used_seconds is None, -(r.time_used_seconds or 0)))
    elif sort == "integrity_desc":
        filtered.sort(key=lambda r: r.integrity_event_count, reverse=True)
    elif sort == "started_desc":
        filtered.sort(key=lambda r: r.started_at, reverse=True)
    else:  # score_desc
        filtered.sort(key=lambda r: (r.total_score is None, -(r.total_score or 0.0)))

    return AssessmentResultsResponse(
        assessment_id=a.id,
        title=a.title,
        total_marks=round(float(a.total_marks), 2),
        similarity_threshold=float(a.similarity_threshold),
        questions=q_meta,
        histogram=histogram,
        rows=filtered,
        flagged_pair_count=len(similar_pairs),
    )


@router.get("/api/assessments/{assessment_id}/similarity", response_model=list[SimilarityPairRead])
def get_assessment_similarity(
    assessment_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    a = _get_owned_assessment(assessment_id, user, session)
    _q_meta, _rows, similar_pairs, *_ = _load_results_bundle(a, session)
    return similar_pairs


@router.get("/api/assessments/{assessment_id}/attempts/{attempt_id}", response_model=AttemptDetailResponse)
def get_attempt_detail(
    assessment_id: int,
    attempt_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    a = _get_owned_assessment(assessment_id, user, session)
    assert a.id is not None
    att = session.exec(
        select(Attempt).where(Attempt.id == attempt_id, Attempt.assessment_id == a.id)
    ).first()
    if att is None or att.id is None:
        raise HTTPException(404, "Attempt not found")
    inv = session.get(Invite, att.invite_id)

    aq_rows, questions_by_id, alloc = _load_assessment_context(a, session)
    all_attempts = list(session.exec(select(Attempt).where(Attempt.assessment_id == a.id)).all())
    all_attempt_ids = [x.id for x in all_attempts if x.id is not None]
    subs_by_q: dict[int, list[Submission]] = defaultdict(list)
    if all_attempt_ids:
        for s in session.exec(select(Submission).where(Submission.attempt_id.in_(all_attempt_ids))).all():
            subs_by_q[s.question_id].append(s)
    similar_pairs = _compute_similarity_pairs(a, aq_rows, questions_by_id, all_attempts, subs_by_q)

    att_subs = list(session.exec(select(Submission).where(Submission.attempt_id == att.id)).all())
    sub_by_q = {s.question_id: s for s in att_subs}
    sub_ids = [s.id for s in att_subs if s.id is not None]

    jobs_by_sub: dict[int, GradeJob] = {}
    grades_by_sub: dict[int, list[Grade]] = defaultdict(list)
    audits_by_sub: dict[int, list[AuditLog]] = defaultdict(list)
    actors: dict[int, User] = {}

    if sub_ids:
        for j in session.exec(select(GradeJob).where(GradeJob.submission_id.in_(sub_ids))).all():
            jobs_by_sub[j.submission_id] = j
        for g in session.exec(
            select(Grade)
            .where(Grade.submission_id.in_(sub_ids))
            .order_by(Grade.created_at.desc(), Grade.id.desc())
        ).all():
            grades_by_sub[g.submission_id].append(g)
        all_audits = list(
            session.exec(
                select(AuditLog)
                .where(AuditLog.submission_id.in_(sub_ids))
                .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
            ).all()
        )
        actor_ids = {aud.actor_id for aud in all_audits}
        if actor_ids:
            for u in session.exec(select(User).where(User.id.in_(actor_ids))).all():
                if u.id is not None:
                    actors[u.id] = u
        for aud in all_audits:
            if aud.submission_id is not None:
                audits_by_sub[aud.submission_id].append(aud)

    revs_by_q: dict[int, list[DraftRevision]] = defaultdict(list)
    for rev in session.exec(
        select(DraftRevision)
        .where(DraftRevision.attempt_id == att.id)
        .order_by(DraftRevision.saved_at, DraftRevision.id)
    ).all():
        revs_by_q[rev.question_id].append(rev)
    drafts_by_q = {
        d.question_id: d
        for d in session.exec(select(Draft).where(Draft.attempt_id == att.id)).all()
    }

    q_details: list[AttemptQuestionDetailRead] = []
    total_score = 0.0
    has_any_score = False
    grading_complete = True

    for aq in aq_rows:
        q = questions_by_id.get(aq.question_id)
        q_title = q.title if q else f"Question {aq.question_id}"
        q_diff = q.difficulty if q else ""
        q_max = alloc.get(aq.question_id, 0.0)
        sub = sub_by_q.get(aq.question_id)

        revs = revs_by_q.get(aq.question_id, [])
        if revs:
            timeline = [
                DraftRevisionRead(
                    id=r.id,
                    language=r.language,
                    code=r.code,
                    saved_at=as_utc(r.saved_at) or r.saved_at,
                )
                for r in revs
                if r.id is not None
            ]
        elif aq.question_id in drafts_by_q:
            d = drafts_by_q[aq.question_id]
            timeline = [
                DraftRevisionRead(
                    id=d.id or 0,
                    language=d.language,
                    code=d.code,
                    saved_at=as_utc(d.updated_at) or d.updated_at,
                )
            ]
        else:
            timeline = []

        if sub is None or sub.id is None:
            q_details.append(
                AttemptQuestionDetailRead(
                    question_id=aq.question_id,
                    title=q_title,
                    difficulty=q_diff,
                    order=aq.order,
                    points_weight=aq.points_weight,
                    max_marks=q_max,
                    job_state="not_submitted",
                    drafts_timeline=timeline,
                )
            )
            continue

        j = jobs_by_sub.get(sub.id)
        g_list = grades_by_sub.get(sub.id, [])
        latest_g = g_list[0] if g_list else None
        aud_list = audits_by_sub.get(sub.id, [])
        eff_score, auto_score, active_ov = resolve_effective_score(latest_g, aud_list, q_max)
        j_state = j.state if j is not None else "queued"
        if j_state in ("queued", "running"):
            grading_complete = False
        if eff_score is not None:
            total_score += eff_score
            has_any_score = True

        grade_history: list[GradeHistoryRead] = []
        for idx, g in enumerate(g_list):
            if g.id is None:
                continue
            raw_max = 10.0
            if isinstance(g.result_json, dict) and g.result_json.get("max_score") is not None:
                raw_max = float(g.result_json["max_score"])
            grade_history.append(
                GradeHistoryRead(
                    id=g.id,
                    score=float(g.score),
                    max_score=raw_max,
                    marks=grade_marks(g, q_max) or 0.0,
                    max_marks=q_max,
                    is_current=(idx == 0),
                    created_at=as_utc(g.created_at) or g.created_at,
                    result_json=g.result_json if isinstance(g.result_json, dict) else {},
                )
            )

        q_pairs = [
            p for p in similar_pairs
            if p.question_id == aq.question_id and (p.attempt_a_id == att.id or p.attempt_b_id == att.id)
        ]

        q_details.append(
            AttemptQuestionDetailRead(
                question_id=aq.question_id,
                title=q_title,
                difficulty=q_diff,
                order=aq.order,
                points_weight=aq.points_weight,
                max_marks=q_max,
                submission_id=sub.id,
                language=sub.language,
                source=sub.source,
                submitted_code=sub.code,
                submitted_at=as_utc(sub.created_at) or sub.created_at,
                job_id=j.id if j else None,
                job_state=j_state,
                job_attempts=j.attempts if j else None,
                job_error=j.error if j else None,
                effective_score=eff_score,
                latest_auto_score=auto_score,
                overridden=active_ov is not None,
                active_override=_audit_read(active_ov, actors) if active_ov else None,
                grade_history=grade_history,
                audit_history=[_audit_read(aud, actors) for aud in aud_list],
                drafts_timeline=timeline,
                similar_pairs=q_pairs,
            )
        )

    integrity_events = [
        IntegrityEventDetailRead(
            id=ev.id,
            event_type=ev.event_type,
            char_count=ev.char_count,
            occurred_at=as_utc(ev.occurred_at) or ev.occurred_at,
            client_timestamp=as_utc(ev.client_timestamp),
        )
        for ev in session.exec(
            select(IntegrityEvent)
            .where(IntegrityEvent.attempt_id == att.id)
            .order_by(IntegrityEvent.occurred_at, IntegrityEvent.id)
        ).all()
        if ev.id is not None
    ]

    return AttemptDetailResponse(
        assessment_id=a.id,
        assessment_title=a.title,
        total_marks=round(float(a.total_marks), 2),
        similarity_threshold=float(a.similarity_threshold),
        attempt_id=att.id,
        candidate_name=att.candidate_name,
        invite_email=inv.email if inv else None,
        invite_label=inv.label if inv else None,
        status=att.status,
        started_at=as_utc(att.started_at) or att.started_at,
        deadline=as_utc(att.deadline) or att.deadline,
        submitted_at=as_utc(att.submitted_at),
        time_used_seconds=_time_used_seconds(att),
        total_score=round(total_score, 2) if has_any_score else None,
        grading_complete=grading_complete,
        questions=q_details,
        integrity_events=integrity_events,
    )


@router.post("/api/submissions/{submission_id}/regrade", response_model=GradeJobRead)
def regrade_submission(
    submission_id: int,
    req: RegradeRequest | None = None,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """Queue a new grading run for a submission while keeping every prior Grade row."""
    assert user.id is not None
    sub, att, a, q_max = _resolve_owned_submission(submission_id, user, session)
    assert sub.id is not None and a.id is not None

    job = session.exec(select(GradeJob).where(GradeJob.submission_id == sub.id)).first()
    now = utcnow()
    if job is None:
        job = GradeJob(
            submission_id=sub.id,
            state="queued",
            attempts=0,
            error=None,
            created_at=now,
            updated_at=now,
        )
    else:
        if job.state == "running":
            raise HTTPException(409, "Submission is currently being graded")
        job.state = "queued"
        job.attempts = 0
        job.error = None
        job.updated_at = now
    session.add(job)

    latest_g = session.exec(
        select(Grade)
        .where(Grade.submission_id == sub.id)
        .order_by(Grade.created_at.desc(), Grade.id.desc())
        .limit(1)
    ).first()
    reason = (req.reason.strip() if req else "") or "Manual regrade requested"
    session.add(
        AuditLog(
            assessment_id=a.id,
            attempt_id=att.id,
            submission_id=sub.id,
            question_id=sub.question_id,
            actor_id=user.id,
            action="regrade",
            original_score=grade_marks(latest_g, q_max),
            new_score=None,
            max_score=q_max,
            reason=reason,
            created_at=now,
        )
    )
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


@router.post("/api/submissions/{submission_id}/override", response_model=AuditLogRead)
def override_submission_score(
    submission_id: int,
    req: OverrideRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """Set a manual score override (in question allocated marks) with a required reason."""
    assert user.id is not None
    reason = req.reason.strip()
    if not reason:
        raise HTTPException(400, "A reason is required for manual score overrides")

    sub, att, a, q_max = _resolve_owned_submission(submission_id, user, session)
    assert sub.id is not None and a.id is not None
    if req.new_score < 0 or req.new_score > q_max + 1e-6:
        raise HTTPException(400, f"Score must be between 0 and {fmt_mark(q_max)}")

    latest_g = session.exec(
        select(Grade)
        .where(Grade.submission_id == sub.id)
        .order_by(Grade.created_at.desc(), Grade.id.desc())
        .limit(1)
    ).first()
    existing_audits = list(
        session.exec(select(AuditLog).where(AuditLog.submission_id == sub.id)).all()
    )
    prev_eff, _auto, _ov = resolve_effective_score(latest_g, existing_audits, q_max)

    aud = AuditLog(
        assessment_id=a.id,
        attempt_id=att.id,
        submission_id=sub.id,
        question_id=sub.question_id,
        actor_id=user.id,
        action="override",
        original_score=prev_eff,
        new_score=round(min(q_max, float(req.new_score)), 2),
        max_score=q_max,
        reason=reason,
        created_at=utcnow(),
    )
    session.add(aud)
    session.commit()
    session.refresh(aud)
    return _audit_read(aud, {user.id: user})


@router.delete("/api/submissions/{submission_id}/override", response_model=AuditLogRead)
def remove_submission_override(
    submission_id: int,
    reason: str = Query(default="Override removed"),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """Remove an active manual override (audited); restores the latest auto-grade score."""
    assert user.id is not None
    clean_reason = reason.strip()
    if not clean_reason:
        raise HTTPException(400, "A reason is required to remove an override")

    sub, att, a, q_max = _resolve_owned_submission(submission_id, user, session)
    assert sub.id is not None and a.id is not None

    existing_audits = list(
        session.exec(select(AuditLog).where(AuditLog.submission_id == sub.id)).all()
    )
    latest_g = session.exec(
        select(Grade)
        .where(Grade.submission_id == sub.id)
        .order_by(Grade.created_at.desc(), Grade.id.desc())
        .limit(1)
    ).first()
    prev_eff, auto_score, active_ov = resolve_effective_score(latest_g, existing_audits, q_max)
    if active_ov is None:
        raise HTTPException(409, "No active override to remove")

    aud = AuditLog(
        assessment_id=a.id,
        attempt_id=att.id,
        submission_id=sub.id,
        question_id=sub.question_id,
        actor_id=user.id,
        action="override_removed",
        original_score=prev_eff,
        new_score=auto_score,
        max_score=q_max,
        reason=clean_reason,
        created_at=utcnow(),
    )
    session.add(aud)
    session.commit()
    session.refresh(aud)
    return _audit_read(aud, {user.id: user})


@router.get("/api/assessments/{assessment_id}/results.csv")
def export_assessment_csv(
    assessment_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    a = _get_owned_assessment(assessment_id, user, session)
    q_meta, rows, *_ = _load_results_bundle(a, session)

    buf = io.StringIO()
    writer = csv.writer(buf)

    header = ["candidate_name", "invite", "status", "started_at", "submitted_at", "time_used_seconds"]
    for qm in q_meta:
        max_label = fmt_mark(qm.max_marks)
        header.extend([
            f"{qm.title} (/{max_label})",
            f"{qm.title} auto_score",
            f"{qm.title} overridden",
            f"{qm.title} override_reason",
        ])
    header.extend([
        f"total_score (/{fmt_mark(a.total_marks)})",
        "total_marks",
        "integrity_events",
        "similar_code_flag",
        "max_similarity",
    ])
    writer.writerow([csv_safe_cell(h) for h in header])

    for r in sorted(rows, key=lambda item: (item.total_score is None, -(item.total_score or 0.0))):
        line = [
            r.candidate_name,
            r.invite_email or r.invite_label or "",
            r.status,
            r.started_at.isoformat(),
            r.submitted_at.isoformat() if r.submitted_at else "",
            r.time_used_seconds if r.time_used_seconds is not None else "",
        ]
        by_q = {qs.question_id: qs for qs in r.question_scores}
        for qm in q_meta:
            qs = by_q.get(qm.question_id)
            line.extend([
                fmt_mark(qs.score) if qs and qs.score is not None else "",
                fmt_mark(qs.auto_score) if qs and qs.auto_score is not None else "",
                "yes" if qs and qs.overridden else "no",
                (qs.override_reason or "") if qs else "",
            ])
        line.extend([
            fmt_mark(r.total_score) if r.total_score is not None else "",
            fmt_mark(r.total_marks),
            r.integrity_event_count,
            "yes" if r.similar_flag else "no",
            f"{r.max_similarity:.2f}" if r.max_similarity is not None else "",
        ])
        writer.writerow([csv_safe_cell(cell) for cell in line])

    slug = "".join(ch if ch.isalnum() else "-" for ch in a.title.lower()).strip("-") or f"assessment-{a.id}"
    return Response(
        content=buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{slug}-results.csv"'},
    )
