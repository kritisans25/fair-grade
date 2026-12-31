export interface Sample {
  name: string
  code: string
  language?: string
}

export interface User {
  id: number
  email: string
  name: string
  role: string
  created_at: string
}

export type QuestionStatus = 'draft' | 'verified' | 'published'

export interface QuestionSummary {
  id: number
  title: string
  difficulty: string
  status: QuestionStatus
  target_tier: number
  target: string
  test_count: number
  created_at: string
  updated_at: string
}

export interface TestCase {
  id: number
  question_id: number
  input_text: string
  expected_output: string
  is_sample: boolean
  origin: 'author' | 'generated'
  order: number
}

export interface SampleTestInput {
  input_text: string
  expected_output: string
}

export interface GateCounterexample {
  sample?: number
  source?: string
  input?: string
  expected?: string | null
  reference_output?: string | null
  brute_output?: string | null
  error?: string | null
}

export interface GateResult {
  id: string
  name: string
  passed: boolean
  warning?: boolean
  detail: string
  counterexample?: GateCounterexample | null
  n_ref?: number | null
  ref_net_ms?: number | null
  max_n?: number | null
  max_n_ms?: number | null
  brute_efficiency?: number | null
  max_efficiency?: number | null
  ratio?: number | null
  total_points?: number
  checked?: number
  failed_count?: number
  mismatches?: number
}

export interface VerificationResults {
  gates?: Record<string, GateResult>
  verified?: boolean
  sandbox?: string
  verified_at?: string
  repair_attempted?: boolean
  repaired_from_gates?: string[]
  repair_error?: string | null
  stale?: boolean
  stale_reason?: string
}

export interface LLMCallUsage {
  purpose: string
  model: string
  prompt_tokens: number
  completion_tokens: number
  total_tokens: number
  elapsed_s: number
  ok: boolean
  error?: string | null
}

export interface LLMSummary {
  calls: number
  models: string[]
  prompt_tokens: number
  completion_tokens: number
  total_tokens: number
  elapsed_s: number
}

export interface QuestionJob {
  id: number
  question_id: number | null
  kind: 'generate' | 'verify' | string
  status: 'queued' | 'running' | 'done' | 'failed' | string
  step: string
  progress: number
  error: string | null
  created_at: string
  updated_at: string
}

export interface RubricCriterion {
  id: string
  description: string
  points: number
}

export interface QuestionDetail extends QuestionSummary {
  statement: string
  input_format: string
  output_format: string
  constraints: string
  starter: string
  checker_kind: 'tokens' | 'float' | 'custom'
  custom_checker: string | null
  generator_source: string
  gen_small_source: string
  validate_source: string
  raw_prompt: string
  start_n: number
  max_n: number
  rubric: RubricCriterion[]
  reference_solution: string
  reference_language: string
  brute_force_solution: string
  samples: Sample[]
  verification_results: VerificationResults
  llm_usage: LLMCallUsage[]
  llm_summary: LLMSummary
  test_cases: TestCase[]
}

export interface QuestionUpdatePayload {
  title?: string
  difficulty?: string
  statement?: string
  input_format?: string
  output_format?: string
  constraints?: string
  starter?: string
  checker_kind?: 'tokens' | 'float' | 'custom'
  custom_checker?: string | null
  generator_source?: string
  gen_small_source?: string
  validate_source?: string
  start_n?: number
  max_n?: number
  target_tier?: number
  rubric?: RubricCriterion[]
  reference_solution?: string
  brute_force_solution?: string
}

export interface TestResult {
  name: string
  input: string
  expected: string
  got: string | null
  error: string | null
  passed: boolean
  ms: number | null
}

export interface Point {
  n: number
  ms: number
}

export interface Complexity {
  tier: number | null
  label: string
  slope?: number | null
  confidence?: string
  note?: string | null
  points: Point[]
}

export interface Criterion {
  id: string
  description: string
  max: number
  score: number
  reason: string
}

export interface Part {
  score: number | null
  max?: number
  detail: string
}

export interface GradeResult {
  problem_id: number | string
  score: number
  max_score: number
  verdict: string
  breakdown: {
    correctness: Part
    efficiency: Part
    logic: Part
    penalty: Part
  }
  tests: TestResult[]
  fixed_tests: TestResult[] | null
  fatal: { kind: string; error: string } | null
  complexity: Complexity | null
  target: string
  repair: {
    needed: boolean
    attempted: boolean
    minor?: boolean
    penalty?: number
    diff?: string
    changes?: string
    ratio?: number
    changed_tokens?: number
    total_tokens?: number
    fixed_pass_ratio?: number
    error?: string
  }
  logic: {
    available: boolean
    criteria?: Criterion[]
    approach?: string
    summary?: string
    sanitized_code?: string
    error?: string
  }
  notes: string[]
  sandbox: string
  elapsed_s: number
}

export interface Health {
  sandbox: 'docker' | 'local' | 'unavailable'
  llm: boolean
  model: string
}

/* ---------- assessments & candidate testing ---------- */

export interface AssessmentQuestionIn {
  question_id: number
  order: number
  points_weight: number
}

export interface AssessmentQuestionRead {
  question_id: number
  title: string
  difficulty: string
  status: string
  order: number
  points_weight: number
}

export interface InviteRead {
  id: number
  email: string | null
  label: string | null
  token: string
  used_at: string | null
  attempt_status: string | null
  candidate_name: string | null
  created_at: string
}

export interface SubmissionAdminRead {
  id: number
  question_id: number
  question_title: string
  language: string
  source: string
  created_at: string
  job_id: number | null
  job_state: string | null
  job_attempts: number | null
  job_error: string | null
  score: number | null
  max_score: number | null
}

export interface AttemptSummaryRead {
  id: number
  invite_id: number
  invite_email: string | null
  invite_label: string | null
  candidate_name: string
  status: 'in_progress' | 'submitted' | 'expired' | string
  started_at: string
  deadline: string
  submitted_at: string | null
  integrity_counts: Record<string, number>
  submissions: SubmissionAdminRead[]
}

export interface AssessmentSummary {
  id: number
  title: string
  duration_minutes: number
  opens_at: string | null
  closes_at: string | null
  allowed_languages: string[]
  show_score_to_candidate: boolean
  total_marks: number
  similarity_threshold: number
  question_count: number
  invite_count: number
  attempt_count: number
  created_at: string
  updated_at: string
}

export interface AssessmentDetail extends AssessmentSummary {
  instructions: string
  questions: AssessmentQuestionRead[]
  invites: InviteRead[]
  attempts: AttemptSummaryRead[]
}

export interface AssessmentWritePayload {
  title: string
  instructions: string
  duration_minutes: number
  opens_at: string | null
  closes_at: string | null
  allowed_languages: string[]
  show_score_to_candidate: boolean
  total_marks: number
  similarity_threshold: number
  questions: AssessmentQuestionIn[]
}

export interface GradeJobRead {
  id: number
  submission_id: number
  state: string
  attempts: number
  error: string | null
  updated_at: string
}

export interface CandidateSampleTest {
  input_text: string
  expected_output: string
}

export interface CandidateQuestion {
  id: number
  title: string
  difficulty: string
  statement: string
  input_format: string
  output_format: string
  constraints: string
  starter: string
  order: number
  points_weight: number
  sample_tests: CandidateSampleTest[]
  status: 'not_started' | 'draft' | 'submitted'
  submitted_at: string | null
}

export interface CandidateDraft {
  question_id: number
  language: string
  code: string
  updated_at: string
}

export interface CandidateBreakdownPart {
  score: number | null
  max: number | null
  detail: string
}

export interface CandidateQuestionScore {
  question_id: number
  title: string
  points_weight: number
  max_marks: number
  job_state: string
  score: number | null
  max_score: number | null
  overridden: boolean
  verdict: string | null
  breakdown: Record<string, CandidateBreakdownPart> | null
}

export interface CandidateScoreSummary {
  total_score: number
  total_marks: number
  total_weighted: number
  max_weighted: number
  grading_complete: boolean
  questions: CandidateQuestionScore[]
}

export interface CandidateAttempt {
  candidate_name: string
  started_at: string
  deadline: string
  submitted_at: string | null
  status: 'in_progress' | 'submitted' | 'expired' | string
}

export interface CandidateAssessmentState {
  title: string
  instructions: string
  duration_minutes: number
  opens_at: string | null
  closes_at: string | null
  allowed_languages: string[]
  show_score_to_candidate: boolean
  server_now: string
  availability: 'open' | 'not_open_yet' | 'closed' | 'used'
  attempt: CandidateAttempt | null
  questions: CandidateQuestion[]
  drafts: CandidateDraft[]
  score_summary: CandidateScoreSummary | null
}

export interface SampleRunResult {
  tests: TestResult[]
  fatal: { kind: string; error: string } | null
  sandbox: string
  remaining_runs_in_window: number
}

export type IntegrityEventType = 'tab_hidden' | 'tab_visible' | 'window_blur' | 'paste'

/* ---------- results dashboard, overrides, audit trail, similarity ---------- */

export interface ResultsQuestionMeta {
  question_id: number
  title: string
  difficulty: string
  order: number
  points_weight: number
  max_marks: number
}

export interface HistogramBin {
  label: string
  min_score: number
  max_score: number
  count: number
}

export interface ResultsQuestionScore {
  question_id: number
  title: string
  submission_id: number | null
  job_id: number | null
  job_state: string
  job_attempts: number | null
  job_error: string | null
  score: number | null
  auto_score: number | null
  max_marks: number
  overridden: boolean
  override_reason: string | null
  override_by: string | null
  override_at: string | null
  grade_count: number
}

export interface ResultsAttemptRow {
  attempt_id: number
  candidate_name: string
  invite_email: string | null
  invite_label: string | null
  status: string
  started_at: string
  deadline: string
  submitted_at: string | null
  time_used_seconds: number | null
  total_score: number | null
  total_marks: number
  grading_complete: boolean
  question_scores: ResultsQuestionScore[]
  integrity_event_count: number
  integrity_counts: Record<string, number>
  similar_flag: boolean
  max_similarity: number | null
  similar_count: number
}

export interface SimilarityPair {
  question_id: number
  question_title: string
  similarity: number
  threshold: number
  label: string
  submission_a_id: number
  attempt_a_id: number
  candidate_a_name: string
  code_a: string
  sanitized_a: string
  submission_b_id: number
  attempt_b_id: number
  candidate_b_name: string
  code_b: string
  sanitized_b: string
}

export interface AssessmentResultsResponse {
  assessment_id: number
  title: string
  total_marks: number
  similarity_threshold: number
  questions: ResultsQuestionMeta[]
  histogram: HistogramBin[]
  rows: ResultsAttemptRow[]
  flagged_pair_count: number
}

export interface AuditLogEntry {
  id: number
  action: 'override' | 'override_removed' | 'regrade' | string
  actor_name: string
  actor_email: string
  original_score: number | null
  new_score: number | null
  max_score: number | null
  reason: string
  created_at: string
}

export interface GradeHistoryItem {
  id: number
  score: number
  max_score: number
  marks: number
  max_marks: number
  is_current: boolean
  created_at: string
  result_json: GradeResult
}

export interface DraftRevisionItem {
  id: number
  language: string
  code: string
  saved_at: string
}

export interface AttemptQuestionDetail {
  question_id: number
  title: string
  difficulty: string
  order: number
  points_weight: number
  max_marks: number
  submission_id: number | null
  language: string | null
  source: string | null
  submitted_code: string | null
  submitted_at: string | null
  job_id: number | null
  job_state: string
  job_attempts: number | null
  job_error: string | null
  effective_score: number | null
  latest_auto_score: number | null
  overridden: boolean
  active_override: AuditLogEntry | null
  grade_history: GradeHistoryItem[]
  audit_history: AuditLogEntry[]
  drafts_timeline: DraftRevisionItem[]
  similar_pairs: SimilarityPair[]
}

export interface IntegrityEventDetail {
  id: number
  event_type: string
  char_count: number | null
  occurred_at: string
  client_timestamp: string | null
}

export interface AttemptDetailResponse {
  assessment_id: number
  assessment_title: string
  total_marks: number
  similarity_threshold: number
  attempt_id: number
  candidate_name: string
  invite_email: string | null
  invite_label: string | null
  status: string
  started_at: string
  deadline: string
  submitted_at: string | null
  time_used_seconds: number | null
  total_score: number | null
  grading_complete: boolean
  questions: AttemptQuestionDetail[]
  integrity_events: IntegrityEventDetail[]
}
