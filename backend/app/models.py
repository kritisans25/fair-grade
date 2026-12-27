"""SQLModel database tables: User, Question, TestCase."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import JSON, Column, ForeignKey, Integer
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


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
