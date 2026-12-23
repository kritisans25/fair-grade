import type { GradeResult, Health, QuestionDetail, QuestionSummary, User } from './types'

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
