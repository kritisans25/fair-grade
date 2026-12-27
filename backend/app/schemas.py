"""Pydantic request and response schemas for auth, questions, and test cases."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

CheckerKind = Literal["tokens", "float", "custom"]
QuestionStatus = Literal["draft", "verified", "published"]
TestOrigin = Literal["author", "generated"]


class SignupRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=8, max_length=256)


class LoginRequest(BaseModel):
    email: str = Field(min_length=1, max_length=320)
    password: str = Field(min_length=1, max_length=256)


class UserRead(BaseModel):
    id: int
    email: str
    name: str
    role: str
    created_at: datetime


class RubricCriterionIn(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    description: str = Field(min_length=1)
    points: int = Field(ge=1, le=100)


class SampleIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    code: str


class SampleTestIn(BaseModel):
    input_text: str
    expected_output: str


class QuestionGenerateRequest(BaseModel):
    raw_text: str = Field(min_length=10, max_length=20_000)
    sample_tests: list[SampleTestIn] = Field(default_factory=list)


class JobRead(BaseModel):
    id: int
    question_id: int | None
    kind: str
    status: str
    step: str
    progress: int
    error: str | None
    created_at: datetime
    updated_at: datetime


class TestCaseCreate(BaseModel):
    input_text: str
    expected_output: str
    is_sample: bool = False
    origin: TestOrigin = "author"
    order: int = 0


class TestCaseUpdate(BaseModel):
    input_text: str | None = None
    expected_output: str | None = None
    is_sample: bool | None = None
    origin: TestOrigin | None = None
    order: int | None = None


class TestCaseRead(BaseModel):
    id: int
    question_id: int
    input_text: str
    expected_output: str
    is_sample: bool
    origin: str
    order: int


class QuestionCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    difficulty: str = Field(default="Medium", max_length=30)
    statement: str = Field(min_length=1)
    input_format: str = Field(min_length=1)
    output_format: str = Field(min_length=1)
    constraints: str = ""
    starter: str = ""
    checker_kind: CheckerKind = "tokens"
    custom_checker: str | None = None
    generator_source: str = "def gen(n, rng):\n    return f'{n}\\n'\n"
    start_n: int = Field(default=512, ge=1)
    max_n: int = Field(default=1 << 20, ge=1)
    target_tier: int = Field(default=2, ge=0, le=4)
    rubric: list[RubricCriterionIn] = Field(default_factory=list)
    reference_solution: str = ""
    reference_language: str = "python"
    samples: list[SampleIn] = Field(default_factory=list)
    status: QuestionStatus = "draft"
    test_cases: list[TestCaseCreate] = Field(default_factory=list)


class QuestionUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    difficulty: str | None = Field(default=None, max_length=30)
    statement: str | None = Field(default=None, min_length=1)
    input_format: str | None = Field(default=None, min_length=1)
    output_format: str | None = Field(default=None, min_length=1)
    constraints: str | None = None
    starter: str | None = None
    checker_kind: CheckerKind | None = None
    custom_checker: str | None = None
    generator_source: str | None = None
    start_n: int | None = Field(default=None, ge=1)
    max_n: int | None = Field(default=None, ge=1)
    target_tier: int | None = Field(default=None, ge=0, le=4)
    rubric: list[RubricCriterionIn] | None = None
    reference_solution: str | None = None
    reference_language: str | None = None
    brute_force_solution: str | None = None
    gen_small_source: str | None = None
    validate_source: str | None = None
    raw_prompt: str | None = None
    samples: list[SampleIn] | None = None
    status: QuestionStatus | None = None


class QuestionSummary(BaseModel):
    id: int
    title: str
    difficulty: str
    status: str
    target_tier: int
    target: str
    test_count: int
    created_at: datetime
    updated_at: datetime


class QuestionDetail(QuestionSummary):
    statement: str
    input_format: str
    output_format: str
    constraints: str
    starter: str
    checker_kind: str
    custom_checker: str | None
    generator_source: str
    start_n: int
    max_n: int
    rubric: list[dict]
    reference_solution: str
    reference_language: str
    brute_force_solution: str
    gen_small_source: str
    validate_source: str
    raw_prompt: str
    samples: list[dict]
    verification_results: dict
    llm_usage: list[dict]
    llm_summary: dict
    test_cases: list[TestCaseRead]


class TryRequest(BaseModel):
    code: str = Field(max_length=20_000)
