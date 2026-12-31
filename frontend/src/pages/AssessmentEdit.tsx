import { useCallback, useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import * as api from '../api'
import type {
  AssessmentDetail,
  AssessmentQuestionIn,
  QuestionSummary,
} from '../types'

const ALL_LANGUAGES = ['python', 'cpp', 'java']

function toLocalInput(iso: string | null): string {
  if (!iso) return ''
  const d = new Date(iso)
  const offset = d.getTimezoneOffset() * 60_000
  return new Date(d.getTime() - offset).toISOString().slice(0, 16)
}

function fromLocalInput(val: string): string | null {
  if (!val.trim()) return null
  const d = new Date(val)
  return Number.isNaN(d.getTime()) ? null : d.toISOString()
}

export default function AssessmentEdit({ onUnauthorized }: { onUnauthorized: () => void }) {
  const { id } = useParams<{ id: string }>()
  return <AssessmentEditInner key={id ?? 'new'} id={id ?? null} onUnauthorized={onUnauthorized} />
}

function AssessmentEditInner({
  id,
  onUnauthorized,
}: {
  id: string | null
  onUnauthorized: () => void
}) {
  const navigate = useNavigate()
  const isNew = !id

  const [published, setPublished] = useState<QuestionSummary[]>([])
  const [detail, setDetail] = useState<AssessmentDetail | null>(null)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const [title, setTitle] = useState('')
  const [instructions, setInstructions] = useState('')
  const [durationMinutes, setDurationMinutes] = useState(60)
  const [opensAt, setOpensAt] = useState('')
  const [closesAt, setClosesAt] = useState('')
  const [allowedLanguages, setAllowedLanguages] = useState<string[]>(['python'])
  const [showScore, setShowScore] = useState(false)
  const [totalMarks, setTotalMarks] = useState(100)
  const [similarityThreshold, setSimilarityThreshold] = useState(0.85)
  const [selectedQuestions, setSelectedQuestions] = useState<AssessmentQuestionIn[]>([])

  const [emailsText, setEmailsText] = useState('')
  const [linkCount, setLinkCount] = useState(2)
  const [labelPrefix, setLabelPrefix] = useState('Candidate')
  const [copiedToken, setCopiedToken] = useState<string | null>(null)
  const [nowMs, setNowMs] = useState(() => Date.now())

  const applyDetail = useCallback((d: AssessmentDetail) => {
    setDetail(d)
    setNowMs(Date.now())
    setTitle(d.title)
    setInstructions(d.instructions)
    setDurationMinutes(d.duration_minutes)
    setOpensAt(toLocalInput(d.opens_at))
    setClosesAt(toLocalInput(d.closes_at))
    setAllowedLanguages(d.allowed_languages.length ? d.allowed_languages : ['python'])
    setShowScore(d.show_score_to_candidate)
    setTotalMarks(d.total_marks ?? 100)
    setSimilarityThreshold(d.similarity_threshold ?? 0.85)
    setSelectedQuestions(
      d.questions.map((q) => ({
        question_id: q.question_id,
        order: q.order,
        points_weight: q.points_weight,
      })),
    )
  }, [])

  const refreshDetail = useCallback(async () => {
    if (!id) return
    try {
      const d = await api.getAssessment(id)
      applyDetail(d)
    } catch (err: unknown) {
      if (err instanceof api.ApiError && err.status === 401) {
        onUnauthorized()
        return
      }
      setError((err as Error).message)
    }
  }, [applyDetail, id, onUnauthorized])

  useEffect(() => {
    let active = true
    Promise.all([
      api.getQuestions(),
      id ? api.getAssessment(id) : Promise.resolve(null),
    ])
      .then(([qs, d]) => {
        if (!active) return
        setPublished(qs.filter((q) => q.status === 'published'))
        if (d) applyDetail(d)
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
  }, [applyDetail, id, onUnauthorized])

  const toggleLanguage = (lang: string) => {
    setAllowedLanguages((prev) => {
      if (prev.includes(lang)) {
        return prev.length === 1 ? prev : prev.filter((l) => l !== lang)
      }
      return [...prev, lang]
    })
  }

  const addQuestion = (qid: number) => {
    setSelectedQuestions((prev) => {
      if (prev.some((p) => p.question_id === qid)) return prev
      return [...prev, { question_id: qid, order: prev.length, points_weight: 1 }]
    })
  }

  const removeQuestion = (qid: number) => {
    setSelectedQuestions((prev) =>
      prev
        .filter((p) => p.question_id !== qid)
        .map((p, i) => ({ ...p, order: i })),
    )
  }

  const moveQuestion = (idx: number, dir: -1 | 1) => {
    setSelectedQuestions((prev) => {
      const next = [...prev]
      const target = idx + dir
      if (target < 0 || target >= next.length) return prev
      const [moved] = next.splice(idx, 1)
      next.splice(target, 0, moved)
      return next.map((p, i) => ({ ...p, order: i }))
    })
  }

  const setWeight = (qid: number, weight: number) => {
    setSelectedQuestions((prev) =>
      prev.map((p) => (p.question_id === qid ? { ...p, points_weight: weight } : p)),
    )
  }

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!title.trim()) {
      setError('Title is required.')
      return
    }
    setSaving(true)
    setError(null)
    setNotice(null)
    const payload = {
      title: title.trim(),
      instructions,
      duration_minutes: Math.max(1, Number(durationMinutes) || 1),
      opens_at: fromLocalInput(opensAt),
      closes_at: fromLocalInput(closesAt),
      allowed_languages: allowedLanguages,
      show_score_to_candidate: showScore,
      total_marks: Math.max(1, Number(totalMarks) || 100),
      similarity_threshold: Math.min(1, Math.max(0.05, Number(similarityThreshold) || 0.85)),
      questions: selectedQuestions.map((q, idx) => ({
        question_id: q.question_id,
        order: idx,
        points_weight: q.points_weight > 0 ? q.points_weight : 1,
      })),
    }
    try {
      if (isNew) {
        const created = await api.createAssessment(payload)
        navigate(`/assessments/${created.id}`, { replace: true })
      } else {
        const updated = await api.updateAssessment(id, payload)
        applyDetail(updated)
        setNotice('Saved assessment.')
      }
    } catch (err: unknown) {
      if (err instanceof api.ApiError && err.status === 401) {
        onUnauthorized()
        return
      }
      setError((err as Error).message)
    } finally {
      setSaving(false)
    }
  }

  const handleCloseEarly = async () => {
    if (!detail) return
    if (!window.confirm('Close this assessment early? New attempts will be blocked, while attempts already in progress keep their full timer.')) {
      return
    }
    setError(null)
    try {
      const updated = await api.closeAssessment(detail.id)
      applyDetail(updated)
      setNotice('Assessment closed to new attempts.')
    } catch (err: unknown) {
      setError((err as Error).message)
    }
  }

  const handleAddEmails = async () => {
    if (!detail) return
    const emails = emailsText
      .split(/[\n,;]+/)
      .map((s) => s.trim())
      .filter(Boolean)
    if (!emails.length) {
      setError('Enter at least one email address.')
      return
    }
    setError(null)
    try {
      await api.createInvites(detail.id, { emails, count: 0, label_prefix: labelPrefix })
      setEmailsText('')
      await refreshDetail()
      setNotice(`Added ${emails.length} invite${emails.length === 1 ? '' : 's'}.`)
    } catch (err: unknown) {
      setError((err as Error).message)
    }
  }

  const handleGenerateLinks = async () => {
    if (!detail) return
    const n = Math.max(1, Math.min(500, Number(linkCount) || 1))
    setError(null)
    try {
      await api.createInvites(detail.id, { emails: [], count: n, label_prefix: labelPrefix })
      await refreshDetail()
      setNotice(`Generated ${n} invite link${n === 1 ? '' : 's'}.`)
    } catch (err: unknown) {
      setError((err as Error).message)
    }
  }

  const copyLink = async (token: string) => {
    const url = `${window.location.origin}/t/${token}`
    try {
      await navigator.clipboard.writeText(url)
      setCopiedToken(token)
      setTimeout(() => setCopiedToken((prev) => (prev === token ? null : prev)), 2000)
    } catch {
      window.prompt('Copy invite link:', url)
    }
  }

  const handleRetryJob = async (jobId: number) => {
    setError(null)
    try {
      await api.retryGradeJob(jobId)
      await refreshDetail()
      setNotice('Re-queued grade job.')
    } catch (err: unknown) {
      setError((err as Error).message)
    }
  }

  if (loading) {
    return (
      <main className="review-wrap">
        <section className="paper review-sheet">
          <p className="lede">Loading assessment…</p>
        </section>
      </main>
    )
  }

  const isClosed = detail?.closes_at ? new Date(detail.closes_at).getTime() <= nowMs : false
  const questionLookup = new Map<number, { title: string; difficulty: string }>()
  for (const q of published) questionLookup.set(q.id, { title: q.title, difficulty: q.difficulty })
  if (detail) {
    for (const q of detail.questions) {
      if (!questionLookup.has(q.question_id)) {
        questionLookup.set(q.question_id, { title: q.title, difficulty: q.difficulty })
      }
    }
  }
  const availableQuestions = published.filter(
    (q) => !selectedQuestions.some((s) => s.question_id === q.id),
  )

  return (
    <main className="review-wrap">
      <section className="paper review-sheet">
        <div className="question-bar bare-bar">
          <Link to="/assessments" className="back-link">← Back to Assessments</Link>
          {detail && (
            <div className="row-actions">
              <span className={`badge ${isClosed ? 'status-draft' : 'status-published'}`}>
                {isClosed ? 'closed' : 'open'}
              </span>
              <Link to={`/assessments/${detail.id}/results`} className="chip">
                View results →
              </Link>
              {!isClosed && (
                <button type="button" className="chip" onClick={handleCloseEarly}>
                  Close early
                </button>
              )}
              <button type="button" className="chip" onClick={refreshDetail}>
                Refresh
              </button>
            </div>
          )}
        </div>

        <h1>{isNew ? 'New assessment' : detail?.title ?? 'Assessment'}</h1>
        {error && <div className="error" role="alert">{error}</div>}
        {notice && <p className="note">{notice}</p>}

        <form className="author-form" onSubmit={handleSave}>
          <label>
            Title
            <input
              type="text"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="e.g. Backend Engineer Screen"
              required
            />
          </label>

          <label>
            Instructions for candidates
            <textarea
              rows={3}
              value={instructions}
              onChange={(e) => setInstructions(e.target.value)}
              placeholder="Read carefully. You can run sample tests before submitting each question."
            />
          </label>

          <div className="field-row">
            <label>
              Duration (minutes)
              <input
                type="number"
                min={1}
                max={1440}
                value={durationMinutes}
                onChange={(e) => setDurationMinutes(Number(e.target.value))}
              />
            </label>
            <label>
              Opens at (optional)
              <input
                type="datetime-local"
                value={opensAt}
                onChange={(e) => setOpensAt(e.target.value)}
              />
            </label>
            <label>
              Closes at (optional)
              <input
                type="datetime-local"
                value={closesAt}
                onChange={(e) => setClosesAt(e.target.value)}
              />
            </label>
          </div>

          <div className="field-row">
            <label>
              Total marks
              <input
                type="number"
                min={1}
                max={10000}
                step={1}
                value={totalMarks}
                onChange={(e) => setTotalMarks(Number(e.target.value))}
              />
            </label>
            <label>
              Similarity threshold (0–1)
              <input
                type="number"
                min={0.05}
                max={1}
                step={0.05}
                value={similarityThreshold}
                onChange={(e) => setSimilarityThreshold(Number(e.target.value))}
              />
            </label>
            <div>
              <span className="field-label">Candidate visibility</span>
              <div className="inline-checks">
                <label className="checkbox-inline">
                  <input
                    type="checkbox"
                    checked={showScore}
                    onChange={(e) => setShowScore(e.target.checked)}
                  />
                  Show final score breakdown
                </label>
              </div>
            </div>
          </div>

          <div className="field-row two-col">
            <div>
              <span className="field-label">Allowed languages</span>
              <div className="inline-checks">
                {ALL_LANGUAGES.map((lang) => (
                  <label key={lang} className="checkbox-inline">
                    <input
                      type="checkbox"
                      checked={allowedLanguages.includes(lang)}
                      onChange={() => toggleLanguage(lang)}
                    />
                    {lang}
                  </label>
                ))}
              </div>
            </div>
          </div>

          <div className="review-section">
            <div className="section-head">
              <h2>Questions ({selectedQuestions.length})</h2>
              <span className="meta">Only published questions can be selected.</span>
            </div>

            {selectedQuestions.length === 0 ? (
              <p className="lede">No questions added yet.</p>
            ) : (
              <ul className="q-list">
                {selectedQuestions.map((item, idx) => {
                  const info = questionLookup.get(item.question_id)
                  return (
                    <li key={item.question_id} className="q-row">
                      <div className="q-info">
                        <strong>{idx + 1}. {info?.title ?? `Question #${item.question_id}`}</strong>
                        {info?.difficulty && <span className="q-meta"> · {info.difficulty}</span>}
                      </div>
                      <div className="row-actions">
                        <label className="weight-field">
                          Weight
                          <input
                            type="number"
                            min={0.1}
                            step={0.5}
                            value={item.points_weight}
                            onChange={(e) => setWeight(item.question_id, Number(e.target.value))}
                          />
                        </label>
                        <button type="button" className="chip" disabled={idx === 0} onClick={() => moveQuestion(idx, -1)}>↑</button>
                        <button type="button" className="chip" disabled={idx === selectedQuestions.length - 1} onClick={() => moveQuestion(idx, 1)}>↓</button>
                        <button type="button" className="chip" onClick={() => removeQuestion(item.question_id)}>Remove</button>
                      </div>
                    </li>
                  )
                })}
              </ul>
            )}

            {availableQuestions.length > 0 ? (
              <div className="samples">
                <span>Add published question:</span>
                {availableQuestions.map((q) => (
                  <button
                    key={q.id}
                    type="button"
                    className="chip"
                    onClick={() => addQuestion(q.id)}
                  >
                    + {q.title}
                  </button>
                ))}
              </div>
            ) : (
              <p className="meta">
                {published.length === 0
                  ? 'No published questions yet. Verify and publish questions first.'
                  : 'All published questions are already in this assessment.'}
              </p>
            )}
          </div>

          <div className="inline-actions">
            <button type="submit" className="grade" disabled={saving}>
              {saving ? 'Saving…' : isNew ? 'Create assessment' : 'Save changes'}
            </button>
          </div>
        </form>

        {detail && (
          <>
            <section className="review-section">
              <h2>Invites ({detail.invites.length})</h2>
              <div className="field-row two-col">
                <div className="add-test-box">
                  <h3>Add by email list</h3>
                  <textarea
                    rows={3}
                    value={emailsText}
                    onChange={(e) => setEmailsText(e.target.value)}
                    placeholder="alice@example.com, bob@example.com (one per line or comma-separated)"
                  />
                  <div>
                    <button type="button" className="chip" onClick={handleAddEmails}>
                      Add email invites
                    </button>
                  </div>
                </div>
                <div className="add-test-box">
                  <h3>Generate links</h3>
                  <div className="field-row two-col">
                    <label>
                      Count
                      <input
                        type="number"
                        min={1}
                        max={500}
                        value={linkCount}
                        onChange={(e) => setLinkCount(Number(e.target.value))}
                      />
                    </label>
                    <label>
                      Label prefix
                      <input
                        type="text"
                        value={labelPrefix}
                        onChange={(e) => setLabelPrefix(e.target.value)}
                      />
                    </label>
                  </div>
                  <div>
                    <button type="button" className="chip" onClick={handleGenerateLinks}>
                      Generate {linkCount} {linkCount === 1 ? 'link' : 'links'}
                    </button>
                  </div>
                </div>
              </div>

              {detail.invites.length > 0 && (
                <table className="usage-table">
                  <thead>
                    <tr>
                      <th>Recipient / Label</th>
                      <th>Link</th>
                      <th>Status</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {detail.invites.map((inv) => {
                      const path = `/t/${inv.token}`
                      return (
                        <tr key={inv.id}>
                          <td>{inv.email ?? inv.label ?? `Invite #${inv.id}`}</td>
                          <td><code>{path}</code></td>
                          <td>
                            {inv.attempt_status
                              ? `${inv.candidate_name ?? 'Candidate'} (${inv.attempt_status})`
                              : 'unused'}
                          </td>
                          <td>
                            <button type="button" className="chip" onClick={() => copyLink(inv.token)}>
                              {copiedToken === inv.token ? 'Copied' : 'Copy link'}
                            </button>
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              )}
            </section>

            <section className="review-section">
              <div className="section-head">
                <h2>Attempts ({detail.attempts.length})</h2>
                <button type="button" className="chip" onClick={refreshDetail}>Refresh statuses</button>
              </div>
              {detail.attempts.length === 0 ? (
                <p className="lede">No candidates have started yet.</p>
              ) : (
                <ul className="attempt-list">
                  {detail.attempts.map((att) => (
                    <li key={att.id} className="attempt-card">
                      <div className="section-head">
                        <div>
                          <strong>{att.candidate_name}</strong>{' '}
                          <span className="meta">({att.invite_email ?? att.invite_label ?? `Invite #${att.invite_id}`})</span>
                        </div>
                        <span className={`badge ${att.status === 'submitted' ? 'status-published' : att.status === 'expired' ? 'status-draft' : 'status-verified'}`}>
                          {att.status}
                        </span>
                      </div>
                      <p className="meta">
                        Started {new Date(att.started_at).toLocaleString()} · Deadline {new Date(att.deadline).toLocaleString()}
                        {att.submitted_at ? ` · Finished ${new Date(att.submitted_at).toLocaleString()}` : ''}
                      </p>
                      {Object.keys(att.integrity_counts).length > 0 && (
                        <p className="meta">
                          Activity log (informational only):{' '}
                          {Object.entries(att.integrity_counts).map(([k, v]) => `${k}: ${v}`).join(' · ')}
                        </p>
                      )}
                      {att.submissions.length === 0 ? (
                        <p className="meta">No submissions yet.</p>
                      ) : (
                        <table className="usage-table">
                          <thead>
                            <tr>
                              <th>Question</th>
                              <th>Source</th>
                              <th>Grade job</th>
                              <th>Score</th>
                              <th />
                            </tr>
                          </thead>
                          <tbody>
                            {att.submissions.map((s) => (
                              <tr key={s.id}>
                                <td>{s.question_title}</td>
                                <td>{s.source}</td>
                                <td>
                                  {s.job_state ?? '—'}
                                  {s.job_attempts != null ? ` (tries: ${s.job_attempts})` : ''}
                                  {s.job_error && <div className="job-err-text">{s.job_error}</div>}
                                </td>
                                <td>
                                  {s.score != null ? `${s.score}/${s.max_score ?? 10}` : '—'}
                                </td>
                                <td>
                                  {s.job_state === 'failed' && s.job_id != null && (
                                    <button type="button" className="chip" onClick={() => handleRetryJob(s.job_id!)}>
                                      Retry job
                                    </button>
                                  )}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </>
        )}
      </section>
    </main>
  )
}
