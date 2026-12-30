import { useCallback, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import * as api from '../api'
import type { AssessmentResultsResponse, HistogramBin, SimilarityPair } from '../types'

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

export default function AssessmentResults({ onUnauthorized }: { onUnauthorized: () => void }) {
  const { id } = useParams<{ id: string }>()
  return <AssessmentResultsInner key={id ?? ''} id={id ?? ''} onUnauthorized={onUnauthorized} />
}

function AssessmentResultsInner({ id, onUnauthorized }: { id: string; onUnauthorized: () => void }) {
  const [data, setData] = useState<AssessmentResultsResponse | null>(null)
  const [pairs, setPairs] = useState<SimilarityPair[]>([])
  const [statusFilter, setStatusFilter] = useState('all')
  const [search, setSearch] = useState('')
  const [sort, setSort] = useState('score_desc')
  const [showSimilarity, setShowSimilarity] = useState(false)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const loadResults = useCallback(async () => {
    try {
      const [res, sim] = await Promise.all([
        api.getAssessmentResults(id, { status: statusFilter, q: search, sort }),
        api.getAssessmentSimilarity(id),
      ])
      setData(res)
      setPairs(sim)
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
  }, [id, onUnauthorized, search, sort, statusFilter])

  useEffect(() => {
    const t = setTimeout(() => {
      void loadResults()
    }, 150)
    return () => clearTimeout(t)
  }, [loadResults])

  if (loading && !data) {
    return (
      <main className="review-wrap">
        <section className="paper review-sheet">
          <p className="lede">Loading results…</p>
        </section>
      </main>
    )
  }

  return (
    <main className="results-wrap">
      <section className="paper review-sheet">
        <div className="question-bar bare-bar">
          <div className="row-actions">
            <Link to="/assessments" className="back-link">← Assessments</Link>
            <Link to={`/assessments/${id}`} className="back-link">Settings &amp; invites</Link>
          </div>
          <div className="row-actions">
            <button type="button" className="chip" onClick={() => setShowSimilarity((v) => !v)}>
              Similar code ({pairs.length})
            </button>
            <a href={api.assessmentCsvUrl(id)} className="q-open" download>
              Export CSV
            </a>
          </div>
        </div>

        <div className="questions-head">
          <div>
            <h1>{data?.title ?? 'Assessment'} — Results</h1>
            {data && (
              <p className="meta">
                Total marks: {fmtMark(data.total_marks)} ·{' '}
                {data.questions.map((q) => `${q.title} (/${fmtMark(q.max_marks)})`).join(' · ')} ·{' '}
                Similarity threshold: {Math.round(data.similarity_threshold * 100)}%
              </p>
            )}
          </div>
        </div>

        {error && <div className="error" role="alert">{error}</div>}

        {data && (
          <section className="histogram-box" aria-label="Score distribution">
            <h2>Score distribution (out of {fmtMark(data.total_marks)})</h2>
            <HistogramChart bins={data.histogram} />
          </section>
        )}

        <div className="results-controls">
          <input
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search name or email…"
            aria-label="Search candidates"
          />
          <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)} aria-label="Filter by status">
            <option value="all">All statuses</option>
            <option value="submitted">Submitted</option>
            <option value="expired">Expired</option>
            <option value="in_progress">In progress</option>
          </select>
          <select value={sort} onChange={(e) => setSort(e.target.value)} aria-label="Sort rows">
            <option value="score_desc">Score: high to low</option>
            <option value="score_asc">Score: low to high</option>
            <option value="name">Name: A to Z</option>
            <option value="time_asc">Time used: fastest</option>
            <option value="time_desc">Time used: slowest</option>
            <option value="integrity_desc">Activity events: most</option>
            <option value="started_desc">Started: newest</option>
          </select>
          <button type="button" className="chip" onClick={() => void loadResults()}>Refresh</button>
        </div>

        {data && data.rows.length === 0 ? (
          <p className="lede">No matching attempts.</p>
        ) : data && (
          <div className="table-scroll">
            <table className="results-table">
              <thead>
                <tr>
                  <th>Candidate</th>
                  <th>Status</th>
                  <th>Total</th>
                  {data.questions.map((q) => (
                    <th key={q.question_id}>{q.title}<br /><small>/{fmtMark(q.max_marks)}</small></th>
                  ))}
                  <th>Time used</th>
                  <th>Activity</th>
                  <th>Flags</th>
                </tr>
              </thead>
              <tbody>
                {data.rows.map((row) => (
                  <tr key={row.attempt_id}>
                    <td>
                      <Link to={`/assessments/${id}/attempts/${row.attempt_id}`} className="q-title">
                        {row.candidate_name}
                      </Link>
                      {(row.invite_email || row.invite_label) && (
                        <div className="meta">{row.invite_email ?? row.invite_label}</div>
                      )}
                    </td>
                    <td>
                      <span className={`badge ${row.status === 'submitted' ? 'status-published' : row.status === 'expired' ? 'status-draft' : 'status-verified'}`}>
                        {row.status}
                      </span>
                    </td>
                    <td className="score-cell">
                      <strong>{row.total_score != null ? `${fmtMark(row.total_score)} / ${fmtMark(row.total_marks)}` : '—'}</strong>
                      {!row.grading_complete && <div className="meta">grading…</div>}
                    </td>
                    {row.question_scores.map((qs) => (
                      <td key={qs.question_id}>
                        {qs.score != null ? (
                          <>
                            <span>{fmtMark(qs.score)} / {fmtMark(qs.max_marks)}</span>
                            {qs.overridden && (
                              <div className="meta override-tag" title={qs.override_reason ?? ''}>
                                overridden (auto: {fmtMark(qs.auto_score)})
                              </div>
                            )}
                          </>
                        ) : (
                          <span className="meta">{qs.job_state}</span>
                        )}
                      </td>
                    ))}
                    <td>{fmtDuration(row.time_used_seconds)}</td>
                    <td>{row.integrity_event_count}</td>
                    <td>
                      {row.similar_flag ? (
                        <button
                          type="button"
                          className="badge flag-similar"
                          onClick={() => setShowSimilarity(true)}
                          title="Review side by side — a human should decide"
                        >
                          Similar code ({row.max_similarity != null ? `${Math.round(row.max_similarity * 100)}%` : ''})
                        </button>
                      ) : (
                        <span className="meta">—</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {(showSimilarity || pairs.length > 0) && (
          <section className="review-section">
            <div className="section-head">
              <h2>Similar code pairs ({pairs.length})</h2>
              <span className="meta">
                Automated prompt for human review after stripping comments and renaming variables. Not a finding of misconduct.
              </span>
            </div>
            {pairs.length === 0 ? (
              <p className="lede">No pairs exceeded the similarity threshold.</p>
            ) : (
              <div className="sim-pairs">
                {pairs.map((p, idx) => (
                  <article key={`${p.question_id}-${p.submission_a_id}-${p.submission_b_id}-${idx}`} className="sim-card">
                    <div className="section-head">
                      <div>
                        <span className="badge flag-similar">Similar code</span>{' '}
                        <strong>{p.question_title}</strong> —{' '}
                        <Link to={`/assessments/${id}/attempts/${p.attempt_a_id}`}>{p.candidate_a_name}</Link>
                        {' & '}
                        <Link to={`/assessments/${id}/attempts/${p.attempt_b_id}`}>{p.candidate_b_name}</Link>
                      </div>
                      <span className="meta">
                        {Math.round(p.similarity * 100)}% overlap (threshold {Math.round(p.threshold * 100)}%)
                      </span>
                    </div>
                    <div className="sim-grid">
                      <div>
                        <div className="meta"><strong>{p.candidate_a_name}</strong></div>
                        <pre className="code">{p.code_a}</pre>
                      </div>
                      <div>
                        <div className="meta"><strong>{p.candidate_b_name}</strong></div>
                        <pre className="code">{p.code_b}</pre>
                      </div>
                    </div>
                  </article>
                ))}
              </div>
            )}
          </section>
        )}
      </section>
    </main>
  )
}

function HistogramChart({ bins }: { bins: HistogramBin[] }) {
  const maxCount = Math.max(1, ...bins.map((b) => b.count))
  const width = 760
  const height = 160
  const padLeft = 30
  const padBottom = 30
  const padTop = 16
  const plotW = width - padLeft - 12
  const plotH = height - padTop - padBottom
  const barW = plotW / Math.max(1, bins.length)

  return (
    <figure className="histogram">
      <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label="Score distribution histogram">
        <line x1={padLeft} y1={padTop + plotH} x2={width - 12} y2={padTop + plotH} stroke="#c9d3dd" />
        {bins.map((b, i) => {
          const h = (b.count / maxCount) * plotH
          const x = padLeft + i * barW + 4
          const y = padTop + plotH - h
          return (
            <g key={b.label}>
              <rect
                x={x}
                y={y}
                width={Math.max(4, barW - 8)}
                height={h}
                rx={2}
                fill={b.count > 0 ? '#1b2433' : '#dbe3ea'}
              />
              {b.count > 0 && (
                <text x={x + (barW - 8) / 2} y={Math.max(12, y - 4)} textAnchor="middle" fontSize="11" fill="#1b2433">
                  {b.count}
                </text>
              )}
              <text x={x + (barW - 8) / 2} y={height - 10} textAnchor="middle" fontSize="9.5" fill="#56637a">
                {b.label}
              </text>
            </g>
          )
        })}
      </svg>
    </figure>
  )
}
