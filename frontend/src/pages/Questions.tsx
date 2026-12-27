import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import * as api from '../api'
import type { QuestionSummary } from '../types'

export default function Questions({ onUnauthorized }: { onUnauthorized: () => void }) {
  const [questions, setQuestions] = useState<QuestionSummary[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let active = true
    api.getQuestions()
      .then((qs) => {
        if (active) setQuestions(qs)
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
      <section className="paper questions-sheet" aria-label="My questions">
        <div className="questions-head">
          <div>
            <h1>My questions</h1>
            <p className="meta">Select a question to inspect its tests and run code against the grader.</p>
          </div>
          <div className="head-actions">
            <span className="count-pill">{questions.length} {questions.length === 1 ? 'question' : 'questions'}</span>
            <Link to="/questions/new" className="q-open primary-link">+ New question</Link>
          </div>
        </div>

        {error && <div className="error" role="alert">{error}</div>}
        {loading && <p className="lede">Loading your questions…</p>}

        {!loading && !error && questions.length === 0 && (
          <div className="empty-list">
            <p className="hand">No questions yet.</p>
            <p>
              Questions you create via the API or seed with <code>python -m app.seed</code> will appear here.
            </p>
          </div>
        )}

        {!loading && questions.length > 0 && (
          <ul className="q-list">
            {questions.map((q) => (
              <li key={q.id} className="q-row">
                <div className="q-info">
                  <div className="q-title-row">
                    <Link to={`/questions/${q.id}`} className="q-title">{q.title}</Link>
                    <span className={`badge status-${q.status}`}>{q.status}</span>
                  </div>
                  <p className="q-meta">
                    {q.difficulty} · {q.test_count} {q.test_count === 1 ? 'test' : 'tests'} · target {q.target} or better
                  </p>
                </div>
                <div className="row-actions">
                  <Link to={`/questions/${q.id}/review`} className="chip">Review &amp; gates</Link>
                  <Link to={`/questions/${q.id}`} className="q-open">Try this question →</Link>
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>
    </main>
  )
}
