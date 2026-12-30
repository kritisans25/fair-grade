import { useCallback, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import * as api from '../api'
import Result from '../Result'
import type { AttemptDetailResponse, AttemptQuestionDetail } from '../types'

function fmtMark(val: number | null | undefined): string {
  if (val == null) return '—'
  const r = Math.round(val * 100) / 100
  return Number.isInteger(r) ? String(r) : String(r)
}

function fmtDuration(seconds: number | null): string {
  if (seconds == null) return '—'
  const m = Math.floor(seconds / 60)
  const s = seconds % 60
  return m >= 60 ? `${Math.floor(m / 60)}h ${m % 60}m` : `${m}m ${s}s`
}

export default function AttemptDetail({ onUnauthorized }: { onUnauthorized: () => void }) {
  const { id, attemptId } = useParams<{ id: string; attemptId: string }>()
  return (
    <AttemptDetailInner
      key={`${id ?? ''}-${attemptId ?? ''}`}
      assessmentId={id ?? ''}
      attemptId={attemptId ?? ''}
      onUnauthorized={onUnauthorized}
    />
  )
}

function AttemptDetailInner({
  assessmentId,
  attemptId,
  onUnauthorized,
}: {
  assessmentId: string
  attemptId: string
  onUnauthorized: () => void
}) {
  const [data, setData] = useState<AttemptDetailResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const load = useCallback(async () => {
    try {
      const res = await api.getAttemptDetail(assessmentId, attemptId)
      setData(res)
      setError(null)
    } catch (err: unknown) {
      if (err instanceof api.ApiError && err.status === 401) {
        onUnauthorized()
        return
      }
      setError((err as Error).message)
    } finally {
      setLoading(false)
    }
  }, [assessmentId, attemptId, onUnauthorized])

  useEffect(() => {
    let active = true
    api.getAttemptDetail(assessmentId, attemptId)
      .then((res) => {
        if (!active) return
        setData(res)
        setError(null)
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
  }, [assessmentId, attemptId, onUnauthorized])

  if (loading && !data) {
    return (
      <main className="review-wrap">
        <section className="paper review-sheet">
          <p className="lede">Loading candidate detail…</p>
        </section>
      </main>
    )
  }

  if (!data) {
    return (
      <main className="review-wrap">
        <section className="paper review-sheet">
          <div className="error" role="alert">{error ?? 'Attempt not found.'}</div>
          <Link to={`/assessments/${assessmentId}/results`} className="q-open">← Back to Results</Link>
        </section>
      </main>
    )
  }

  return (
    <main className="results-wrap">
      <section className="paper review-sheet">
        <div className="question-bar bare-bar">
          <Link to={`/assessments/${assessmentId}/results`} className="back-link">← Back to Results</Link>
          <button type="button" className="chip" onClick={() => void load()}>Refresh</button>
        </div>

        <div className="review-top">
          <div>
            <h1>{data.candidate_name}</h1>
            <p className="meta">
              {data.assessment_title} · {data.invite_email ?? data.invite_label ?? 'Invite'} ·{' '}
              Status: <strong>{data.status}</strong> · Time used: {fmtDuration(data.time_used_seconds)}
            </p>
          </div>
          <div className="total-badge">
            <span className="meta">Total score</span>
            <strong className="total-big">
              {data.total_score != null ? `${fmtMark(data.total_score)} / ${fmtMark(data.total_marks)}` : '—'}
            </strong>
          </div>
        </div>

        {error && <div className="error" role="alert">{error}</div>}
        {notice && <p className="note">{notice}</p>}

        {data.questions.map((q) => (
          <QuestionDetailPanel
            key={q.question_id}
            assessmentId={assessmentId}
            q={q}
            onUpdated={async (msg) => {
              setNotice(msg)
              setError(null)
              await load()
            }}
            onError={(msg) => setError(msg)}
          />
        ))}

        <section className="review-section">
          <h2>Activity &amp; integrity events ({data.integrity_events.length})</h2>
          <p className="meta">Logged for human context only. Never changes any score automatically.</p>
          {data.integrity_events.length === 0 ? (
            <p className="meta">No events logged.</p>
          ) : (
            <table className="usage-table">
              <thead>
                <tr>
                  <th>Time</th>
                  <th>Event</th>
                  <th>Details</th>
                </tr>
              </thead>
              <tbody>
                {data.integrity_events.map((ev) => (
                  <tr key={ev.id}>
                    <td>{new Date(ev.occurred_at).toLocaleString()}</td>
                    <td><code>{ev.event_type}</code></td>
                    <td>{ev.char_count != null ? `${ev.char_count} chars` : '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
      </section>
    </main>
  )
}

function QuestionDetailPanel({
  assessmentId,
  q,
  onUpdated,
  onError,
}: {
  assessmentId: string
  q: AttemptQuestionDetail
  onUpdated: (msg: string) => Promise<void>
  onError: (msg: string) => void
}) {
  const [selectedGradeIdx, setSelectedGradeIdx] = useState(0)
  const [overrideScore, setOverrideScore] = useState<string>(
    q.effective_score != null ? String(q.effective_score) : '0',
  )
  const [overrideReason, setOverrideReason] = useState('')
  const [removeReason, setRemoveReason] = useState('')
  const [busy, setBusy] = useState(false)

  const shownGrade = q.grade_history[selectedGradeIdx] ?? q.grade_history[0] ?? null

  const handleRegrade = async () => {
    if (!q.submission_id || busy) return
    setBusy(true)
    try {
      await api.regradeSubmission(q.submission_id, 'Manual regrade from candidate detail')
      await onUpdated(`Regrade queued for ${q.title}. Previous grades are preserved.`)
    } catch (err: unknown) {
      onError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const handleOverride = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!q.submission_id || busy) return
    const num = Number(overrideScore)
    if (!overrideReason.trim()) {
      onError('A reason is required for a manual score override.')
      return
    }
    if (Number.isNaN(num) || num < 0 || num > q.max_marks) {
      onError(`Score must be between 0 and ${fmtMark(q.max_marks)}.`)
      return
    }
    setBusy(true)
    try {
      await api.overrideSubmission(q.submission_id, num, overrideReason.trim())
      setOverrideReason('')
      await onUpdated(`Override saved for ${q.title}. Original grade remains untouched.`)
    } catch (err: unknown) {
      onError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const handleRemoveOverride = async () => {
    if (!q.submission_id || busy) return
    if (!removeReason.trim()) {
      onError('Please enter a reason before removing the override.')
      return
    }
    setBusy(true)
    try {
      await api.removeOverride(q.submission_id, removeReason.trim())
      setRemoveReason('')
      await onUpdated(`Override removed for ${q.title}. Restored latest auto-grade.`)
    } catch (err: unknown) {
      onError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="review-section">
      <div className="section-head">
        <div>
          <h2>
            {q.title}:{' '}
            {q.effective_score != null ? `${fmtMark(q.effective_score)} / ${fmtMark(q.max_marks)}` : `— / ${fmtMark(q.max_marks)}`}
          </h2>
          <p className="meta">
            {q.overridden
              ? `overridden (latest auto-grade: ${fmtMark(q.latest_auto_score)} / ${fmtMark(q.max_marks)})`
              : `Job: ${q.job_state}`}
            {q.source ? ` · submitted via ${q.source}` : ''}
          </p>
        </div>
        {q.submission_id != null && (
          <button type="button" className="chip" disabled={busy || q.job_state === 'running'} onClick={() => void handleRegrade()}>
            Regrade submission
          </button>
        )}
      </div>

      {q.submitted_code != null ? (
        <details open>
          <summary>Submitted code ({q.language ?? 'python'})</summary>
          <pre className="code">{q.submitted_code}</pre>
        </details>
      ) : (
        <p className="meta">No submission for this question.</p>
      )}

      {q.similar_pairs.length > 0 && (
        <div className="stale-banner">
          {q.similar_pairs.map((p, i) => (
            <div key={i}>
              <span className="badge flag-similar">Similar code</span>{' '}
              {Math.round(p.similarity * 100)}% overlap with{' '}
              <strong>{p.candidate_a_name}</strong> / <strong>{p.candidate_b_name}</strong>.{' '}
              <Link to={`/assessments/${assessmentId}/results`}>View side by side</Link>
            </div>
          ))}
        </div>
      )}

      {q.submission_id != null && (
        <div className="override-panel">
          <h3>Manual score override (out of {fmtMark(q.max_marks)})</h3>
          <form className="override-form" onSubmit={handleOverride}>
            <input
              type="number"
              min={0}
              max={q.max_marks}
              step={0.5}
              value={overrideScore}
              onChange={(e) => setOverrideScore(e.target.value)}
              aria-label={`Override score for ${q.title}`}
            />
            <input
              type="text"
              value={overrideReason}
              onChange={(e) => setOverrideReason(e.target.value)}
              placeholder="Required reason for override…"
              required
            />
            <button type="submit" className="chip" disabled={busy}>Save override</button>
          </form>
          {q.overridden && (
            <div className="override-form" style={{ marginTop: 8 }}>
              <input
                type="text"
                value={removeReason}
                onChange={(e) => setRemoveReason(e.target.value)}
                placeholder="Reason to remove active override…"
              />
              <button type="button" className="chip" disabled={busy} onClick={() => void handleRemoveOverride()}>
                Remove override
              </button>
            </div>
          )}
        </div>
      )}

      {q.grade_history.length > 0 && (
        <div className="block">
          <div className="section-head">
            <h3>Marked script</h3>
            {q.grade_history.length > 1 && (
              <label className="lang-picker">
                Grade run
                <select
                  value={selectedGradeIdx}
                  onChange={(e) => setSelectedGradeIdx(Number(e.target.value))}
                >
                  {q.grade_history.map((g, idx) => (
                    <option key={g.id} value={idx}>
                      {g.is_current ? 'Current' : `Previous #${q.grade_history.length - idx}`} — {fmtMark(g.marks)}/{fmtMark(g.max_marks)} ({new Date(g.created_at).toLocaleString()})
                    </option>
                  ))}
                </select>
              </label>
            )}
          </div>
          {shownGrade && (
            <div className="paper script-embed">
              <Result result={shownGrade.result_json} />
            </div>
          )}
        </div>
      )}

      {q.audit_history.length > 0 && (
        <details open>
          <summary>Audit trail ({q.audit_history.length})</summary>
          <table className="usage-table">
            <thead>
              <tr>
                <th>When</th>
                <th>Action</th>
                <th>Who</th>
                <th>Change</th>
                <th>Reason</th>
              </tr>
            </thead>
            <tbody>
              {q.audit_history.map((a) => (
                <tr key={a.id}>
                  <td>{new Date(a.created_at).toLocaleString()}</td>
                  <td><code>{a.action}</code></td>
                  <td>{a.actor_name}</td>
                  <td>
                    {a.original_score != null ? fmtMark(a.original_score) : '—'} →{' '}
                    {a.new_score != null ? fmtMark(a.new_score) : '(regrade)'}
                    {a.max_score != null ? ` / ${fmtMark(a.max_score)}` : ''}
                  </td>
                  <td>{a.reason}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </details>
      )}

      {q.drafts_timeline.length > 0 && (
        <details>
          <summary>Drafts timeline ({q.drafts_timeline.length} saved revisions)</summary>
          <div className="timeline-list">
            {q.drafts_timeline.map((rev, i) => (
              <div key={`${rev.id}-${i}`} className="timeline-item">
                <div className="meta">
                  #{i + 1} · {new Date(rev.saved_at).toLocaleString()} · {rev.language}
                </div>
                <pre className="code">{rev.code}</pre>
              </div>
            ))}
          </div>
        </details>
      )}
    </section>
  )
}
