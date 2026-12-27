import type {
  GradeResult,
  Health,
  QuestionDetail,
  QuestionJob,
  QuestionSummary,
  QuestionUpdatePayload,
  SampleTestInput,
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

export const tryQuestion = (id: number | string, code: string) =>
  call<GradeResult>(`/api/questions/${id}/try`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ code }),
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
