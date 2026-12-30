"""SQLModel database tables for users, questions, assessments, attempts, and grading."""
from __future__ import annotations

import secrets
from datetime import datetime, timezone

from sqlalchemy import JSON, Column, ForeignKey, Integer, UniqueConstraint
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def as_utc(dt: datetime | None) -> datetime | None:
    """Normalize SQLite naive datetimes and aware datetimes to UTC."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def generate_invite_token() -> str:
    """Generate a URL-safe unguessable token with 192 bits of entropy."""
    return secrets.token_urlsafe(24)


class User(SQLModel, table=True):
    """Recruiter or admin account."""

    id: int | None = Field(default=None, primary_key=True)
    email: str = Field(unique=True, index=True, max_length=320)
    name: str = Field(max_length=120)
    password_hash: str
    role: str = Field(default="recruiter", max_length=20)
    created_at: datetime = Field(default_factory=utcnow)


class Question(SQLModel, table=True):
    """Coding question owned by a recruiter."""

    id: int | None = Field(default=None, primary_key=True)
    owner_id: int = Field(foreign_key="user.id", index=True, nullable=False)
    title: str = Field(max_length=200)
    difficulty: str = Field(default="Medium", max_length=30)
    statement: str
    input_format: str
    output_format: str
    constraints: str = ""
    starter: str = ""
    checker_kind: str = Field(default="tokens", max_length=20)
    custom_checker: str | None = Field(default=None)
    generator_source: str
    start_n: int = 512
    max_n: int = 1 << 20
    target_tier: int = 2
    rubric: list[dict] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    reference_solution: str = ""
    reference_language: str = Field(default="python", max_length=30)
    brute_force_solution: str = ""
    gen_small_source: str = ""
    validate_source: str = ""
    raw_prompt: str = ""
    samples: list[dict] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    verification_results: dict = Field(
        default_factory=dict,
        sa_column=Column(JSON, nullable=False, server_default="{}"),
    )
    llm_usage: list[dict] = Field(
        default_factory=list,
        sa_column=Column(JSON, nullable=False, server_default="[]"),
    )
    status: str = Field(default="draft", max_length=20)
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class QuestionJob(SQLModel, table=True):
    """Background job tracking question drafting or gate verification progress."""

    id: int | None = Field(default=None, primary_key=True)
    owner_id: int = Field(foreign_key="user.id", index=True, nullable=False)
    question_id: int | None = Field(
        default=None,
        sa_column=Column(Integer, ForeignKey("question.id", ondelete="SET NULL"), index=True, nullable=True),
    )
    kind: str = Field(max_length=20)
    status: str = Field(default="queued", max_length=20)
    step: str = Field(default="Queued", max_length=300)
    progress: int = Field(default=0)
    error: str | None = Field(default=None)
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class TestCase(SQLModel, table=True):
    """Single stdin/stdout test case belonging to a question."""

    id: int | None = Field(default=None, primary_key=True)
    question_id: int = Field(
        sa_column=Column(Integer, ForeignKey("question.id", ondelete="CASCADE"), index=True, nullable=False)
    )
    input_text: str
    expected_output: str
    is_sample: bool = Field(default=False)
    origin: str = Field(default="author", max_length=20)
    order: int = Field(default=0, sa_column=Column("order", Integer, nullable=False, default=0))


class Assessment(SQLModel, table=True):
    """Timed assessment created by a recruiter from published questions."""

    id: int | None = Field(default=None, primary_key=True)
    owner_id: int = Field(foreign_key="user.id", index=True, nullable=False)
    title: str = Field(max_length=200)
    instructions: str = ""
    duration_minutes: int = Field(default=60, ge=1)
    opens_at: datetime | None = Field(default=None)
    closes_at: datetime | None = Field(default=None)
    allowed_languages: list[str] = Field(
        default_factory=lambda: ["python"],
        sa_column=Column(JSON, nullable=False),
    )
    show_score_to_candidate: bool = Field(default=False)
    total_marks: float = Field(default=100.0)
    similarity_threshold: float = Field(default=0.85)
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class AssessmentQuestion(SQLModel, table=True):
    """Ordered question membership and points weight inside an assessment."""

    __table_args__ = (
        UniqueConstraint("assessment_id", "question_id", name="uq_assessmentquestion_pair"),
    )

    id: int | None = Field(default=None, primary_key=True)
    assessment_id: int = Field(
        sa_column=Column(Integer, ForeignKey("assessment.id", ondelete="CASCADE"), index=True, nullable=False)
    )
    question_id: int = Field(
        sa_column=Column(Integer, ForeignKey("question.id"), index=True, nullable=False)
    )
    order: int = Field(default=0, sa_column=Column("order", Integer, nullable=False, default=0))
    points_weight: float = Field(default=1.0)


class Invite(SQLModel, table=True):
    """Single-use unguessable candidate invite link."""

    id: int | None = Field(default=None, primary_key=True)
    assessment_id: int = Field(
        sa_column=Column(Integer, ForeignKey("assessment.id", ondelete="CASCADE"), index=True, nullable=False)
    )
    email: str | None = Field(default=None, max_length=320)
    label: str | None = Field(default=None, max_length=200)
    token: str = Field(default_factory=generate_invite_token, unique=True, index=True, max_length=128)
    used_at: datetime | None = Field(default=None)
    created_at: datetime = Field(default_factory=utcnow)


class Attempt(SQLModel, table=True):
    """A candidate's single timed attempt for an invite."""

    id: int | None = Field(default=None, primary_key=True)
    invite_id: int = Field(
        sa_column=Column(
            Integer, ForeignKey("invite.id", ondelete="CASCADE"), unique=True, index=True, nullable=False
        )
    )
    assessment_id: int = Field(
        sa_column=Column(Integer, ForeignKey("assessment.id", ondelete="CASCADE"), index=True, nullable=False)
    )
    candidate_name: str = Field(max_length=200)
    started_at: datetime = Field(default_factory=utcnow)
    deadline: datetime
    submitted_at: datetime | None = Field(default=None)
    status: str = Field(default="in_progress", index=True, max_length=20)


class Draft(SQLModel, table=True):
    """Latest autosaved draft for a question within an attempt."""

    __table_args__ = (
        UniqueConstraint("attempt_id", "question_id", name="uq_draft_attempt_question"),
    )

    id: int | None = Field(default=None, primary_key=True)
    attempt_id: int = Field(
        sa_column=Column(Integer, ForeignKey("attempt.id", ondelete="CASCADE"), index=True, nullable=False)
    )
    question_id: int = Field(
        sa_column=Column(Integer, ForeignKey("question.id"), index=True, nullable=False)
    )
    language: str = Field(default="python", max_length=30)
    code: str = ""
    updated_at: datetime = Field(default_factory=utcnow)


class Submission(SQLModel, table=True):
    """Final locked submission for one question in an attempt."""

    __table_args__ = (
        UniqueConstraint("attempt_id", "question_id", name="uq_submission_attempt_question"),
    )

    id: int | None = Field(default=None, primary_key=True)
    attempt_id: int = Field(
        sa_column=Column(Integer, ForeignKey("attempt.id", ondelete="CASCADE"), index=True, nullable=False)
    )
    question_id: int = Field(
        sa_column=Column(Integer, ForeignKey("question.id"), index=True, nullable=False)
    )
    language: str = Field(default="python", max_length=30)
    code: str = ""
    source: str = Field(default="manual", max_length=20)
    created_at: datetime = Field(default_factory=utcnow)


class GradeJob(SQLModel, table=True):
    """Background grading queue item for one submission."""

    id: int | None = Field(default=None, primary_key=True)
    submission_id: int = Field(
        sa_column=Column(
            Integer, ForeignKey("submission.id", ondelete="CASCADE"), unique=True, index=True, nullable=False
        )
    )
    state: str = Field(default="queued", index=True, max_length=20)
    attempts: int = Field(default=0)
    error: str | None = Field(default=None)
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class Grade(SQLModel, table=True):
    """Persisted grading output and score for one submission (newest row is current)."""

    id: int | None = Field(default=None, primary_key=True)
    submission_id: int = Field(
        sa_column=Column(
            Integer, ForeignKey("submission.id", ondelete="CASCADE"), index=True, nullable=False
        )
    )
    result_json: dict = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    score: float = Field(default=0.0)
    created_at: datetime = Field(default_factory=utcnow)


class DraftRevision(SQLModel, table=True):
    """Historical snapshot saved whenever a candidate's draft code actually changes."""

    id: int | None = Field(default=None, primary_key=True)
    attempt_id: int = Field(
        sa_column=Column(Integer, ForeignKey("attempt.id", ondelete="CASCADE"), index=True, nullable=False)
    )
    question_id: int = Field(
        sa_column=Column(Integer, ForeignKey("question.id"), index=True, nullable=False)
    )
    language: str = Field(default="python", max_length=30)
    code: str = ""
    saved_at: datetime = Field(default_factory=utcnow)


class AuditLog(SQLModel, table=True):
    """Immutable audit trail for manual score overrides, override removals, and regrades."""

    id: int | None = Field(default=None, primary_key=True)
    assessment_id: int = Field(
        sa_column=Column(Integer, ForeignKey("assessment.id", ondelete="CASCADE"), index=True, nullable=False)
    )
    attempt_id: int | None = Field(
        default=None,
        sa_column=Column(Integer, ForeignKey("attempt.id", ondelete="CASCADE"), index=True, nullable=True),
    )
    submission_id: int | None = Field(
        default=None,
        sa_column=Column(Integer, ForeignKey("submission.id", ondelete="CASCADE"), index=True, nullable=True),
    )
    question_id: int | None = Field(
        default=None,
        sa_column=Column(Integer, ForeignKey("question.id"), index=True, nullable=True),
    )
    actor_id: int = Field(foreign_key="user.id", index=True, nullable=False)
    action: str = Field(max_length=30)  # override | override_removed | regrade
    original_score: float | None = Field(default=None)
    new_score: float | None = Field(default=None)
    max_score: float | None = Field(default=None)
    reason: str = ""
    created_at: datetime = Field(default_factory=utcnow)


class IntegrityEvent(SQLModel, table=True):
    """Logged-only candidate activity signal (never affects grading or scores)."""

    id: int | None = Field(default=None, primary_key=True)
    attempt_id: int = Field(
        sa_column=Column(Integer, ForeignKey("attempt.id", ondelete="CASCADE"), index=True, nullable=False)
    )
    event_type: str = Field(max_length=30)
    char_count: int | None = Field(default=None)
    occurred_at: datetime = Field(default_factory=utcnow)
    client_timestamp: datetime | None = Field(default=None)
