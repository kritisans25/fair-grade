import type {
  AssessmentDetail,
  AssessmentResultsResponse,
  AssessmentSummary,
  AssessmentWritePayload,
  AttemptDetailResponse,
  AuditLogEntry,
  CandidateAssessmentState,
  GradeJobRead,
  GradeResult,
  Health,
  IntegrityEventType,
  InviteRead,
  QuestionDetail,
  QuestionJob,
  QuestionSummary,
  QuestionUpdatePayload,
  SampleRunResult,
  SampleTestInput,
  SimilarityPair,
  TestCase,
  User,
} from './types'

export class ApiError extends Error {
  status: number

  constructor(message: string, status: number) {
    super(message)
    this.status = status
  }
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response
  try {
    res = await fetch(path, { credentials: 'include', ...init })
  } catch {
    throw new ApiError('Cannot reach the grading server. Start it with `uvicorn app.main:app` in backend/.', 0)
  }
  if (!res.ok) {
    let detail = `Server returned ${res.status}`
    try {
      const body = await res.json()
      if (typeof body.detail === 'string') detail = body.detail
    } catch {
      /* keep the status message */
    }
    throw new ApiError(detail, res.status)
  }
  if (res.status === 204) return undefined as T
  return res.json() as Promise<T>
}

export const getHealth = () => call<Health>('/api/health')

export const me = () => call<User>('/api/auth/me')

export const login = (email: string, password: string) =>
  call<User>('/api/auth/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email, password }),
  })

export const signup = (name: string, email: string, password: string) =>
  call<User>('/api/auth/signup', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name, email, password }),
  })

export const logout = () => call<{ ok: boolean }>('/api/auth/logout', { method: 'POST' })

export const getQuestions = () => call<QuestionSummary[]>('/api/questions')

export const getQuestion = (id: number | string) => call<QuestionDetail>(`/api/questions/${id}`)

export const tryQuestion = (id: number | string, code: string, language = 'python') =>
  call<GradeResult>(`/api/questions/${id}/try`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ code, language }),
  })

export const generateQuestion = (raw_text: string, sample_tests: SampleTestInput[]) =>
  call<QuestionJob>('/api/questions/generate', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ raw_text, sample_tests }),
  })

export const getJob = (jobId: number) => call<QuestionJob>(`/api/jobs/${jobId}`)

export const updateQuestion = (id: number | string, payload: QuestionUpdatePayload) =>
  call<QuestionDetail>(`/api/questions/${id}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })

export const verifyQuestion = (id: number | string) =>
  call<QuestionJob>(`/api/questions/${id}/verify`, { method: 'POST' })

export const publishQuestion = (id: number | string) =>
  call<QuestionDetail>(`/api/questions/${id}/publish`, { method: 'POST' })

export const createTestCase = (
  questionId: number | string,
  payload: { input_text: string; expected_output: string; is_sample: boolean; origin: 'author' | 'generated'; order: number },
) =>
  call<TestCase>(`/api/questions/${questionId}/tests`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })

export const updateTestCase = (
  questionId: number | string,
  testId: number,
  payload: { input_text?: string; expected_output?: string; is_sample?: boolean },
) =>
  call<TestCase>(`/api/questions/${questionId}/tests/${testId}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })

export const deleteTestCase = (questionId: number | string, testId: number) =>
  call<void>(`/api/questions/${questionId}/tests/${testId}`, { method: 'DELETE' })

/* ---------- assessments (recruiter) ---------- */

export const getAssessments = () => call<AssessmentSummary[]>('/api/assessments')

export const getAssessment = (id: number | string) =>
  call<AssessmentDetail>(`/api/assessments/${id}`)

export const createAssessment = (payload: AssessmentWritePayload) =>
  call<AssessmentDetail>('/api/assessments', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })

export const updateAssessment = (id: number | string, payload: Partial<AssessmentWritePayload>) =>
  call<AssessmentDetail>(`/api/assessments/${id}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })

export const closeAssessment = (id: number | string) =>
  call<AssessmentDetail>(`/api/assessments/${id}/close`, { method: 'POST' })

export const createInvites = (
  id: number | string,
  payload: { emails: string[]; count: number; label_prefix: string },
) =>
  call<InviteRead[]>(`/api/assessments/${id}/invites`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })

export const retryGradeJob = (jobId: number) =>
  call<GradeJobRead>(`/api/grade-jobs/${jobId}/retry`, { method: 'POST' })

/* ---------- results dashboard, overrides, regrade, similarity ---------- */

export const getAssessmentResults = (
  id: number | string,
  params?: { status?: string; q?: string; sort?: string },
) => {
  const sp = new URLSearchParams()
  if (params?.status && params.status !== 'all') sp.set('status', params.status)
  if (params?.q?.trim()) sp.set('q', params.q.trim())
  if (params?.sort) sp.set('sort', params.sort)
  const qs = sp.toString()
  return call<AssessmentResultsResponse>(`/api/assessments/${id}/results${qs ? `?${qs}` : ''}`)
}

export const getAssessmentSimilarity = (id: number | string) =>
  call<SimilarityPair[]>(`/api/assessments/${id}/similarity`)

export const getAttemptDetail = (assessmentId: number | string, attemptId: number | string) =>
  call<AttemptDetailResponse>(`/api/assessments/${assessmentId}/attempts/${attemptId}`)

export const regradeSubmission = (submissionId: number, reason = 'Manual regrade requested') =>
  call<GradeJobRead>(`/api/submissions/${submissionId}/regrade`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ reason }),
  })

export const overrideSubmission = (submissionId: number, new_score: number, reason: string) =>
  call<AuditLogEntry>(`/api/submissions/${submissionId}/override`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ new_score, reason }),
  })

export const removeOverride = (submissionId: number, reason: string) =>
  call<AuditLogEntry>(
    `/api/submissions/${submissionId}/override?reason=${encodeURIComponent(reason)}`,
    { method: 'DELETE' },
  )

export const assessmentCsvUrl = (id: number | string) => `/api/assessments/${id}/results.csv`

/* ---------- candidate test flow (no auth) ---------- */

export const getCandidateView = (token: string) =>
  call<CandidateAssessmentState>(`/api/t/${encodeURIComponent(token)}`)

export const startAttempt = (token: string, candidate_name: string) =>
  call<CandidateAssessmentState>(`/api/t/${encodeURIComponent(token)}/start`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ candidate_name }),
  })

export const saveDraft = (token: string, questionId: number, language: string, code: string) =>
  call<{ question_id: number; language: string; updated_at: string }>(
    `/api/t/${encodeURIComponent(token)}/drafts/${questionId}`,
    {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ language, code }),
    },
  )

export const runSamples = (token: string, questionId: number, language: string, code: string) =>
  call<SampleRunResult>(
    `/api/t/${encodeURIComponent(token)}/questions/${questionId}/run-samples`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ language, code }),
    },
  )

export const submitQuestion = (token: string, questionId: number, language: string, code: string) =>
  call<{ submission_id: number; question_id: number; created_at: string; job_state: string }>(
    `/api/t/${encodeURIComponent(token)}/questions/${questionId}/submit`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ language, code }),
    },
  )

export const finishAttempt = (
  token: string,
  drafts: { question_id: number; language: string; code: string }[],
) =>
  call<{ status: string; submitted_at: string; queued_submissions: number }>(
    `/api/t/${encodeURIComponent(token)}/finish`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ drafts }),
    },
  )

export const logIntegrityEvent = (
  token: string,
  event_type: IntegrityEventType,
  char_count?: number,
) =>
  fetch(`/api/t/${encodeURIComponent(token)}/integrity`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    keepalive: true,
    body: JSON.stringify({
      event_type,
      char_count: char_count ?? null,
      client_timestamp: new Date().toISOString(),
    }),
  }).catch(() => {})
