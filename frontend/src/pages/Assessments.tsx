import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import * as api from '../api'
import type { AssessmentSummary } from '../types'

function formatDate(iso: string | null) {
  if (!iso) return '—'
  return new Date(iso).toLocaleString()
}

export default function Assessments({ onUnauthorized }: { onUnauthorized: () => void }) {
  const [items, setItems] = useState<AssessmentSummary[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [nowMs, setNowMs] = useState(() => Date.now())

  useEffect(() => {
    let active = true
    api.getAssessments()
      .then((res) => {
        if (active) {
          setItems(res)
          setNowMs(Date.now())
        }
      })
      .catch((err: unknown) => {
        if (!active) return
        if (err instanceof api.ApiError && err.status === 401) {
          onUnauthorized()
          return
        }
        setError((err as Error).message)
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => {
      active = false
    }
  }, [onUnauthorized])

  return (
    <main className="questions-wrap">
      <section className="paper questions-sheet" aria-label="Assessments">
        <div className="questions-head">
          <div>
            <h1>Assessments</h1>
            <p className="meta">Build timed assessments from published questions and invite candidates via unique links.</p>
          </div>
          <div className="head-actions">
            <span className="count-pill">{items.length} {items.length === 1 ? 'assessment' : 'assessments'}</span>
            <Link to="/assessments/new" className="q-open primary-link">+ New assessment</Link>
          </div>
        </div>

        {error && <div className="error" role="alert">{error}</div>}
        {loading && <p className="lede">Loading assessments…</p>}

        {!loading && !error && items.length === 0 && (
          <div className="empty-list">
            <p className="hand">No assessments yet.</p>
            <p>Create an assessment from your published questions to generate candidate invite links.</p>
          </div>
        )}

        {!loading && items.length > 0 && (
          <ul className="q-list">
            {items.map((a) => {
              const isClosed = a.closes_at ? new Date(a.closes_at).getTime() <= nowMs : false
              return (
                <li key={a.id} className="q-row">
                  <div className="q-info">
                    <div className="q-title-row">
                      <Link to={`/assessments/${a.id}`} className="q-title">{a.title}</Link>
                      <span className={`badge ${isClosed ? 'status-draft' : 'status-published'}`}>
                        {isClosed ? 'closed' : 'open'}
                      </span>
                    </div>
                    <p className="q-meta">
                      {a.duration_minutes} min · {a.question_count} {a.question_count === 1 ? 'question' : 'questions'} ·{' '}
                      {a.invite_count} {a.invite_count === 1 ? 'invite' : 'invites'} ·{' '}
                      {a.attempt_count} {a.attempt_count === 1 ? 'attempt' : 'attempts'}
                      {a.closes_at ? ` · closes ${formatDate(a.closes_at)}` : ''}
                    </p>
                  </div>
                  <div className="row-actions">
                    <Link to={`/assessments/${a.id}/results`} className="chip">Results</Link>
                    <Link to={`/assessments/${a.id}`} className="q-open">Manage →</Link>
                  </div>
                </li>
              )
            })}
          </ul>
        )}
      </section>
    </main>
  )
}
