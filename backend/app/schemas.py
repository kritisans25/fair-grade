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
    language: str = Field(default="python", max_length=30)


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
    language: str = Field(default="python", max_length=30)


# --- assessments & candidate testing -----------------------------------------

IntegrityEventType = Literal["tab_hidden", "tab_visible", "window_blur", "paste"]


class AssessmentQuestionIn(BaseModel):
    question_id: int
    order: int = 0
    points_weight: float = Field(default=1.0, gt=0, le=1000)


class AssessmentCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    instructions: str = ""
    duration_minutes: int = Field(default=60, ge=1, le=24 * 60)
    opens_at: datetime | None = None
    closes_at: datetime | None = None
    allowed_languages: list[str] = Field(default_factory=lambda: ["python"], min_length=1)
    show_score_to_candidate: bool = False
    total_marks: float = Field(default=100.0, gt=0, le=10_000)
    similarity_threshold: float = Field(default=0.85, gt=0, le=1.0)
    questions: list[AssessmentQuestionIn] = Field(default_factory=list)


class AssessmentUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    instructions: str | None = None
    duration_minutes: int | None = Field(default=None, ge=1, le=24 * 60)
    opens_at: datetime | None = None
    closes_at: datetime | None = None
    allowed_languages: list[str] | None = Field(default=None, min_length=1)
    show_score_to_candidate: bool | None = None
    total_marks: float | None = Field(default=None, gt=0, le=10_000)
    similarity_threshold: float | None = Field(default=None, gt=0, le=1.0)
    questions: list[AssessmentQuestionIn] | None = None


class AssessmentQuestionRead(BaseModel):
    question_id: int
    title: str
    difficulty: str
    status: str
    order: int
    points_weight: float


class InviteCreateRequest(BaseModel):
    emails: list[str] = Field(default_factory=list)
    count: int = Field(default=0, ge=0, le=500)
    label_prefix: str = Field(default="Candidate", max_length=120)


class InviteRead(BaseModel):
    id: int
    email: str | None
    label: str | None
    token: str
    used_at: datetime | None
    attempt_status: str | None
    candidate_name: str | None
    created_at: datetime


class SubmissionAdminRead(BaseModel):
    id: int
    question_id: int
    question_title: str
    language: str
    source: str
    created_at: datetime
    job_id: int | None
    job_state: str | None
    job_attempts: int | None
    job_error: str | None
    score: float | None
    max_score: float | None


class AttemptSummaryRead(BaseModel):
    id: int
    invite_id: int
    invite_email: str | None
    invite_label: str | None
    candidate_name: str
    status: str
    started_at: datetime
    deadline: datetime
    submitted_at: datetime | None
    integrity_counts: dict[str, int]
    submissions: list[SubmissionAdminRead]


class AssessmentSummary(BaseModel):
    id: int
    title: str
    duration_minutes: int
    opens_at: datetime | None
    closes_at: datetime | None
    allowed_languages: list[str]
    show_score_to_candidate: bool
    total_marks: float
    similarity_threshold: float
    question_count: int
    invite_count: int
    attempt_count: int
    created_at: datetime
    updated_at: datetime


class AssessmentDetail(AssessmentSummary):
    instructions: str
    questions: list[AssessmentQuestionRead]
    invites: list[InviteRead]
    attempts: list[AttemptSummaryRead]


class GradeJobRead(BaseModel):
    id: int
    submission_id: int
    state: str
    attempts: int
    error: str | None
    updated_at: datetime


# --- candidate-facing schemas (no hidden tests, no rubrics) ------------------

class CandidateSampleTest(BaseModel):
    input_text: str
    expected_output: str


class CandidateQuestionRead(BaseModel):
    id: int
    title: str
    difficulty: str
    statement: str
    input_format: str
    output_format: str
    constraints: str
    starter: str
    order: int
    points_weight: float
    sample_tests: list[CandidateSampleTest]
    status: Literal["not_started", "draft", "submitted"]
    submitted_at: datetime | None = None


class CandidateDraftRead(BaseModel):
    question_id: int
    language: str
    code: str
    updated_at: datetime


class CandidateBreakdownPart(BaseModel):
    score: float | None
    max: float | None = None
    detail: str


class CandidateQuestionScore(BaseModel):
    question_id: int
    title: str
    points_weight: float
    max_marks: float
    job_state: str
    score: float | None = None
    max_score: float | None = None
    overridden: bool = False
    verdict: str | None = None
    breakdown: dict[str, CandidateBreakdownPart] | None = None


class CandidateScoreSummary(BaseModel):
    total_score: float
    total_marks: float
    total_weighted: float
    max_weighted: float
    grading_complete: bool
    questions: list[CandidateQuestionScore]


class CandidateAttemptRead(BaseModel):
    candidate_name: str
    started_at: datetime
    deadline: datetime
    submitted_at: datetime | None
    status: str


class CandidateAssessmentState(BaseModel):
    title: str
    instructions: str
    duration_minutes: int
    opens_at: datetime | None
    closes_at: datetime | None
    allowed_languages: list[str]
    show_score_to_candidate: bool
    server_now: datetime
    availability: Literal["open", "not_open_yet", "closed", "used"]
    attempt: CandidateAttemptRead | None = None
    questions: list[CandidateQuestionRead] = Field(default_factory=list)
    drafts: list[CandidateDraftRead] = Field(default_factory=list)
    score_summary: CandidateScoreSummary | None = None


class StartAttemptRequest(BaseModel):
    candidate_name: str = Field(min_length=1, max_length=200)


class DraftSaveRequest(BaseModel):
    language: str = Field(default="python", max_length=30)
    code: str = Field(max_length=50_000)


class DraftSaveResponse(BaseModel):
    question_id: int
    language: str
    updated_at: datetime


class RunSamplesRequest(BaseModel):
    language: str = Field(default="python", max_length=30)
    code: str = Field(max_length=50_000)


class SampleRunResult(BaseModel):
    tests: list[dict]
    fatal: dict | None = None
    sandbox: str
    remaining_runs_in_window: int


class SubmitResponse(BaseModel):
    submission_id: int
    question_id: int
    created_at: datetime
    job_state: str


class FinishDraftItem(BaseModel):
    question_id: int
    language: str = Field(default="python", max_length=30)
    code: str = Field(max_length=50_000)


class FinishAttemptRequest(BaseModel):
    drafts: list[FinishDraftItem] = Field(default_factory=list)


class FinishAttemptResponse(BaseModel):
    status: str
    submitted_at: datetime
    queued_submissions: int


class IntegrityEventRequest(BaseModel):
    event_type: IntegrityEventType
    char_count: int | None = Field(default=None, ge=0, le=1_000_000)
    client_timestamp: datetime | None = None


# --- results dashboard, overrides, audit log, similarity ---------------------

class ResultsQuestionMeta(BaseModel):
    question_id: int
    title: str
    difficulty: str
    order: int
    points_weight: float
    max_marks: float


class HistogramBin(BaseModel):
    label: str
    min_score: float
    max_score: float
    count: int


class ResultsQuestionScore(BaseModel):
    question_id: int
    title: str
    submission_id: int | None = None
    job_id: int | None = None
    job_state: str
    job_attempts: int | None = None
    job_error: str | None = None
    score: float | None = None
    auto_score: float | None = None
    max_marks: float
    overridden: bool = False
    override_reason: str | None = None
    override_by: str | None = None
    override_at: datetime | None = None
    grade_count: int = 0


class ResultsAttemptRow(BaseModel):
    attempt_id: int
    candidate_name: str
    invite_email: str | None = None
    invite_label: str | None = None
    status: str
    started_at: datetime
    deadline: datetime
    submitted_at: datetime | None = None
    time_used_seconds: int | None = None
    total_score: float | None = None
    total_marks: float
    grading_complete: bool
    question_scores: list[ResultsQuestionScore]
    integrity_event_count: int
    integrity_counts: dict[str, int]
    similar_flag: bool
    max_similarity: float | None = None
    similar_count: int


class SimilarityPairRead(BaseModel):
    question_id: int
    question_title: str
    similarity: float
    threshold: float
    label: str
    submission_a_id: int
    attempt_a_id: int
    candidate_a_name: str
    code_a: str
    sanitized_a: str
    submission_b_id: int
    attempt_b_id: int
    candidate_b_name: str
    code_b: str
    sanitized_b: str


class AssessmentResultsResponse(BaseModel):
    assessment_id: int
    title: str
    total_marks: float
    similarity_threshold: float
    questions: list[ResultsQuestionMeta]
    histogram: list[HistogramBin]
    rows: list[ResultsAttemptRow]
    flagged_pair_count: int


class AuditLogRead(BaseModel):
    id: int
    action: str
    actor_name: str
    actor_email: str
    original_score: float | None = None
    new_score: float | None = None
    max_score: float | None = None
    reason: str
    created_at: datetime


class GradeHistoryRead(BaseModel):
    id: int
    score: float
    max_score: float
    marks: float
    max_marks: float
    is_current: bool
    created_at: datetime
    result_json: dict


class DraftRevisionRead(BaseModel):
    id: int
    language: str
    code: str
    saved_at: datetime


class AttemptQuestionDetailRead(BaseModel):
    question_id: int
    title: str
    difficulty: str
    order: int
    points_weight: float
    max_marks: float
    submission_id: int | None = None
    language: str | None = None
    source: str | None = None
    submitted_code: str | None = None
    submitted_at: datetime | None = None
    job_id: int | None = None
    job_state: str
    job_attempts: int | None = None
    job_error: str | None = None
    effective_score: float | None = None
    latest_auto_score: float | None = None
    overridden: bool = False
    active_override: AuditLogRead | None = None
    grade_history: list[GradeHistoryRead] = Field(default_factory=list)
    audit_history: list[AuditLogRead] = Field(default_factory=list)
    drafts_timeline: list[DraftRevisionRead] = Field(default_factory=list)
    similar_pairs: list[SimilarityPairRead] = Field(default_factory=list)


class IntegrityEventDetailRead(BaseModel):
    id: int
    event_type: str
    char_count: int | None = None
    occurred_at: datetime
    client_timestamp: datetime | None = None


class AttemptDetailResponse(BaseModel):
    assessment_id: int
    assessment_title: str
    total_marks: float
    similarity_threshold: float
    attempt_id: int
    candidate_name: str
    invite_email: str | None = None
    invite_label: str | None = None
    status: str
    started_at: datetime
    deadline: datetime
    submitted_at: datetime | None = None
    time_used_seconds: int | None = None
    total_score: float | None = None
    grading_complete: bool
    questions: list[AttemptQuestionDetailRead]
    integrity_events: list[IntegrityEventDetailRead]


class OverrideRequest(BaseModel):
    new_score: float = Field(ge=0)
    reason: str = Field(max_length=2000)


class RegradeRequest(BaseModel):
    reason: str = Field(default="Manual regrade requested", max_length=2000)
