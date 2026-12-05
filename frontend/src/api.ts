import type { GradeResult, Health, Problem } from './types'

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response
  try {
    res = await fetch(path, init)
  } catch {
    throw new Error('Cannot reach the grading server. Start it with `uvicorn app.main:app` in backend/.')
  }
  if (!res.ok) {
    let detail = `Server returned ${res.status}`
    try {
      const body = await res.json()
      if (typeof body.detail === 'string') detail = body.detail
    } catch {
      /* keep the status message */
    }
    throw new Error(detail)
  }
  return res.json() as Promise<T>
}

export const getHealth = () => call<Health>('/api/health')
export const getProblems = () => call<Problem[]>('/api/problems')
export const grade = (problem_id: string, code: string) =>
  call<GradeResult>('/api/grade', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ problem_id, code }),
  })
