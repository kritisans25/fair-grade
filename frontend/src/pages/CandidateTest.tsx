import { useCallback, useEffect, useRef, useState } from 'react'
import { useParams } from 'react-router-dom'
import Editor, { type OnMount } from '@monaco-editor/react'
import * as api from '../api'
import { LANGUAGE_LABELS, isAnyStarter, starterForLanguage } from '../starters'
import type {
  CandidateAssessmentState,
  CandidateQuestion,
  SampleRunResult,
} from '../types'

function fmtMark(val: number | null | undefined): string {
  if (val == null) return '—'
  const r = Math.round(val * 100) / 100
  return Number.isInteger(r) ? String(r) : String(r)
}

function formatCountdown(msRemaining: number): string {
  const totalSec = Math.max(0, Math.floor(msRemaining / 1000))
  const h = Math.floor(totalSec / 3600)
  const m = Math.floor((totalSec % 3600) / 60)
  const s = totalSec % 60
  const pad = (n: number) => String(n).padStart(2, '0')
  return h > 0 ? `${h}:${pad(m)}:${pad(s)}` : `${pad(m)}:${pad(s)}`
}

export default function CandidateTest() {
  const { token } = useParams<{ token: string }>()
  return <CandidateTestInner key={token ?? ''} token={token ?? ''} />
}

function CandidateTestInner({ token }: { token: string }) {
  const [state, setState] = useState<CandidateAssessmentState | null>(null)
  const [loading, setLoading] = useState(Boolean(token))
  const [error, setError] = useState<string | null>(null)
  const [candidateName, setCandidateName] = useState('')
  const [starting, setStarting] = useState(false)

  const [activeQid, setActiveQid] = useState<number | null>(null)
  const [drafts, setDrafts] = useState<Record<number, { language: string; code: string }>>({})
  const dirtyRef = useRef<Set<number>>(new Set())
  const draftsRef = useRef<Record<number, { language: string; code: string }>>({})
  const stateRef = useRef<CandidateAssessmentState | null>(null)

  const [saveLabel, setSaveLabel] = useState<string>('')
  const [sampleResults, setSampleResults] = useState<Record<number, SampleRunResult>>({})
  const [runningSamples, setRunningSamples] = useState(false)
  const [submittingQ, setSubmittingQ] = useState(false)
  const [finishing, setFinishing] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)

  // Server clock offset: serverNowMs - clientDateNowMs
  const serverOffsetRef = useRef<number>(0)
  const [remainingMs, setRemainingMs] = useState<number>(0)

  useEffect(() => {
    draftsRef.current = drafts
  }, [drafts])

  useEffect(() => {
    stateRef.current = state
  }, [state])

  const hydrate = useCallback((next: CandidateAssessmentState, preserveLocal = false) => {
    serverOffsetRef.current = new Date(next.server_now).getTime() - Date.now()
    setState(next)
    if (next.questions.length > 0) {
      setActiveQid((prev) => (prev != null && next.questions.some((q) => q.id === prev) ? prev : next.questions[0].id))
    }
    const defaultLang = next.allowed_languages[0] ?? 'python'
    setDrafts((prev) => {
      const merged: Record<number, { language: string; code: string }> = preserveLocal ? { ...prev } : {}
      const byQ = new Map(next.drafts.map((d) => [d.question_id, d]))
      for (const q of next.questions) {
        if (preserveLocal && merged[q.id]) continue
        const saved = byQ.get(q.id)
        const lang = saved?.language ?? defaultLang
        merged[q.id] = {
          language: lang,
          code: saved?.code ?? starterForLanguage(lang, q.starter),
        }
      }
      return merged
    })
  }, [])

  const loadView = useCallback(async (preserveLocal = false) => {
    try {
      const next = await api.getCandidateView(token)
      hydrate(next, preserveLocal)
      setError(null)
    } catch (err: unknown) {
      setError((err as Error).message)
    } finally {
      setLoading(false)
    }
  }, [hydrate, token])

  useEffect(() => {
    if (!token) return
    let active = true
    api.getCandidateView(token)
      .then((next) => {
        if (active) hydrate(next, false)
      })
      .catch((err: unknown) => {
        if (active) setError((err as Error).message)
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => {
      active = false
    }
  }, [hydrate, token])

  // Countdown tick synced to server deadline via offset
  const deadlineIso = state?.attempt?.deadline ?? null
  const attemptStatus = state?.attempt?.status ?? null

  useEffect(() => {
    if (!deadlineIso || attemptStatus !== 'in_progress') return
    const deadlineMs = new Date(deadlineIso).getTime()
    const update = () => {
      const approxServerNow = Date.now() + serverOffsetRef.current
      setRemainingMs(Math.max(0, deadlineMs - approxServerNow))
    }
    update()
    const timer = setInterval(update, 1000)
    return () => clearInterval(timer)
  }, [attemptStatus, deadlineIso])

  // Poll after finishing when score breakdown is enabled
  useEffect(() => {
    if (!state || !state.show_score_to_candidate) return
    if (state.attempt?.status !== 'submitted' && state.attempt?.status !== 'expired') return
    if (state.score_summary?.grading_complete) return
    const t = setInterval(() => {
      loadView(true)
    }, 3000)
    return () => clearInterval(t)
  }, [loadView, state])

  const saveQuestionDraft = useCallback(async (qid: number) => {
    const curState = stateRef.current
    if (!curState || curState.attempt?.status !== 'in_progress') return
    const q = curState.questions.find((item) => item.id === qid)
    if (!q || q.status === 'submitted') return
    const d = draftsRef.current[qid]
    if (!d) return
    try {
      await api.saveDraft(token, qid, d.language, d.code)
      dirtyRef.current.delete(qid)
      setSaveLabel(`Saved ${new Date().toLocaleTimeString()}`)
    } catch (err: unknown) {
      if (err instanceof api.ApiError && (err.status === 403 || err.status === 409)) {
        await loadView(true)
      }
    }
  }, [loadView, token])

  // Autosave every 10 seconds while in progress
  useEffect(() => {
    if (attemptStatus !== 'in_progress') return
    const timer = setInterval(() => {
      const dirtyIds = Array.from(dirtyRef.current)
      for (const qid of dirtyIds) {
        void saveQuestionDraft(qid)
      }
    }, 10_000)
    return () => clearInterval(timer)
  }, [attemptStatus, saveQuestionDraft])

  // Integrity signals (logged only, never used to change scores automatically)
  useEffect(() => {
    if (attemptStatus !== 'in_progress') return
    const onVis = () => {
      void api.logIntegrityEvent(token, document.hidden ? 'tab_hidden' : 'tab_visible')
    }
    const onBlur = () => {
      void api.logIntegrityEvent(token, 'window_blur')
    }
    document.addEventListener('visibilitychange', onVis)
    window.addEventListener('blur', onBlur)
    return () => {
      document.removeEventListener('visibilitychange', onVis)
      window.removeEventListener('blur', onBlur)
    }
  }, [attemptStatus, token])

  const handleEditorMount: OnMount = (editor) => {
    editor.onDidPaste((e) => {
      if (stateRef.current?.attempt?.status !== 'in_progress') return
      const model = editor.getModel()
      const charCount = model ? model.getValueInRange(e.range).length : 0
      void api.logIntegrityEvent(token, 'paste', charCount)
    })
  }

  const handleStart = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!candidateName.trim() || starting) return
    setStarting(true)
    setError(null)
    try {
      const next = await api.startAttempt(token, candidateName.trim())
      hydrate(next, false)
    } catch (err: unknown) {
      setError((err as Error).message)
    } finally {
      setStarting(false)
    }
  }

  const switchQuestion = (nextQid: number) => {
    if (activeQid != null && activeQid !== nextQid && dirtyRef.current.has(activeQid)) {
      void saveQuestionDraft(activeQid)
    }
    setActionError(null)
    setActiveQid(nextQid)
  }

  const updateDraft = (qid: number, patch: Partial<{ language: string; code: string }>) => {
    dirtyRef.current.add(qid)
    const current = draftsRef.current[qid] ?? { language: state?.allowed_languages[0] ?? 'python', code: '' }
    const nextDraft = { ...current, ...patch }
    draftsRef.current = { ...draftsRef.current, [qid]: nextDraft }
    setDrafts((prev) => ({ ...prev, [qid]: nextDraft }))
    setState((prev) => {
      if (!prev) return prev
      return {
        ...prev,
        questions: prev.questions.map((q) =>
          q.id === qid && q.status === 'not_started' ? { ...q, status: 'draft' } : q,
        ),
      }
    })
  }

  const handleRunSamples = async () => {
    if (!activeQuestion || runningSamples) return
    const d = drafts[activeQuestion.id]
    if (!d) return
    setRunningSamples(true)
    setActionError(null)
    try {
      const res = await api.runSamples(token, activeQuestion.id, d.language, d.code)
      setSampleResults((prev) => ({ ...prev, [activeQuestion.id]: res }))
    } catch (err: unknown) {
      setActionError((err as Error).message)
    } finally {
      setRunningSamples(false)
    }
  }

  const handleSubmitQuestion = async () => {
    if (!activeQuestion || submittingQ || activeQuestion.status === 'submitted') return
    if (!window.confirm(`Submit "${activeQuestion.title}"? Once submitted, this question will be locked.`)) {
      return
    }
    const d = drafts[activeQuestion.id]
    if (!d) return
    setSubmittingQ(true)
    setActionError(null)
    try {
      await api.submitQuestion(token, activeQuestion.id, d.language, d.code)
      dirtyRef.current.delete(activeQuestion.id)
      await loadView(true)
    } catch (err: unknown) {
      setActionError((err as Error).message)
      await loadView(true)
    } finally {
      setSubmittingQ(false)
    }
  }

  const handleFinish = async () => {
    if (!state || finishing) return
    if (!window.confirm('Finish the test now? Your latest saved drafts for all unsubmitted questions will be submitted for grading.')) {
      return
    }
    setFinishing(true)
    setActionError(null)
    try {
      const unlockedDrafts = state.questions
        .filter((q) => q.status !== 'submitted')
        .map((q) => {
          const d = draftsRef.current[q.id]
          return d ? { question_id: q.id, language: d.language, code: d.code } : null
        })
        .filter((x): x is { question_id: number; language: string; code: string } => x !== null)
      await api.finishAttempt(token, unlockedDrafts)
      dirtyRef.current.clear()
      await loadView(true)
    } catch (err: unknown) {
      setActionError((err as Error).message)
      await loadView(true)
    } finally {
      setFinishing(false)
    }
  }

  const activeQuestion: CandidateQuestion | null =
    state?.questions.find((q) => q.id === activeQid) ?? state?.questions[0] ?? null

  if (loading) {
    return (
      <div className="page">
        <main className="auth-wrap">
          <section className="paper auth-card">
            <p className="lede">Loading assessment…</p>
          </section>
        </main>
      </div>
    )
  }

  if (error && !state) {
    return (
      <div className="page">
        <main className="auth-wrap">
          <section className="paper auth-card">
            <h1>FairGrade</h1>
            <div className="error" role="alert">{error}</div>
          </section>
        </main>
      </div>
    )
  }

  if (!state) return null

  // Pre-start screen
  if (!state.attempt) {
    return (
      <div className="page">
        <header className="masthead">
          <div className="brand">
            <span className="wordmark">FairGrade</span>
            <span className="tagline">Timed coding assessment</span>
          </div>
        </header>
        <main className="questions-wrap">
          <section className="paper questions-sheet">
            <h1>{state.title}</h1>
            <p className="meta">
              Duration: {state.duration_minutes} minutes · Allowed languages: {state.allowed_languages.join(', ')}
            </p>
            {state.instructions && <p className="statement">{state.instructions}</p>}
            {error && <div className="error" role="alert">{error}</div>}

            {state.availability === 'not_open_yet' && (
              <p className="note">
                This assessment opens at {state.opens_at ? new Date(state.opens_at).toLocaleString() : 'a scheduled time'}.
              </p>
            )}
            {state.availability === 'closed' && (
              <p className="note">This assessment is closed and no longer accepts new attempts.</p>
            )}
            {state.availability === 'open' && (
              <form className="auth-form" onSubmit={handleStart}>
                <label>
                  Your full name
                  <input
                    type="text"
                    value={candidateName}
                    onChange={(e) => setCandidateName(e.target.value)}
                    placeholder="Ada Lovelace"
                    required
                  />
                </label>
                <div>
                  <button type="submit" className="grade" disabled={starting || !candidateName.trim()}>
                    {starting ? 'Starting…' : 'Start assessment'}
                  </button>
                </div>
              </form>
            )}
          </section>
        </main>
      </div>
    )
  }

  // Post-finish screen
  if (state.attempt.status !== 'in_progress') {
    const ss = state.score_summary
    return (
      <div className="page">
        <header className="masthead">
          <div className="brand">
            <span className="wordmark">FairGrade</span>
            <span className="tagline">{state.title}</span>
          </div>
        </header>
        <main className="questions-wrap">
          <section className="paper questions-sheet">
            <h1>Assessment {state.attempt.status === 'expired' ? 'ended' : 'submitted'}</h1>
            <p className="lede">
              Thank you, {state.attempt.candidate_name}. Your submissions have been recorded
              {state.attempt.status === 'expired' ? ' when the timer expired' : ''} and are graded in the background.
            </p>
            {state.show_score_to_candidate && ss && (
              <div className="review-section">
                <h2>
                  {ss.grading_complete
                    ? `Final score: ${fmtMark(ss.total_score)} / ${fmtMark(ss.total_marks)}`
                    : 'Grading in progress…'}
                </h2>
                <ul className="q-list">
                  {ss.questions.map((qs) => (
                    <li key={qs.question_id} className="q-row" style={{ display: 'grid', gap: 6 }}>
                      <div className="section-head">
                        <strong>{qs.title}</strong>
                        <span>
                          {qs.score != null
                            ? `${fmtMark(qs.score)} / ${fmtMark(qs.max_marks)}${qs.overridden ? ' (adjusted)' : ''}`
                            : `${qs.job_state} (/${fmtMark(qs.max_marks)})`}
                        </span>
                      </div>
                      {qs.verdict && <p className="meta">{qs.verdict}</p>}
                      {qs.breakdown && (
                        <div className="candidate-breakdown">
                          {Object.entries(qs.breakdown).map(([part, info]) => (
                            <div key={part} className="meta">
                              <strong>{part}:</strong>{' '}
                              {info.score != null ? info.score : '–'}
                              {info.max != null ? `/${info.max}` : ''} — {info.detail}
                            </div>
                          ))}
                        </div>
                      )}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </section>
        </main>
      </div>
    )
  }

  const activeDraft = activeQuestion
    ? (drafts[activeQuestion.id] ?? { language: state.allowed_languages[0] ?? 'python', code: activeQuestion.starter })
    : null
  const isLocked = activeQuestion?.status === 'submitted'
  const activeSampleRun = activeQuestion ? sampleResults[activeQuestion.id] : undefined

  return (
    <div className="page candidate-page">
      <header className="candidate-topbar paper">
        <div className="brand">
          <span className="wordmark">{state.title}</span>
          <span className="tagline">{state.attempt.candidate_name}</span>
        </div>
        <div className="row-actions">
          {saveLabel && <span className="meta">{saveLabel}</span>}
          <span className={`countdown-pill ${remainingMs < 60_000 ? 'urgent' : ''}`} aria-live="off">
            {formatCountdown(remainingMs)}
          </span>
          <button type="button" className="grade finish-btn" disabled={finishing} onClick={handleFinish}>
            {finishing ? 'Finishing…' : 'Finish test'}
          </button>
        </div>
      </header>

      {actionError && <div className="error" role="alert" style={{ marginTop: 12 }}>{actionError}</div>}

      <div className="candidate-layout">
        <aside className="paper candidate-qnav" aria-label="Questions">
          <ul className="qnav-list">
            {state.questions.map((q, idx) => (
              <li key={q.id}>
                <button
                  type="button"
                  className={`qnav-item ${activeQuestion?.id === q.id ? 'active' : ''}`}
                  onClick={() => switchQuestion(q.id)}
                >
                  <span>{idx + 1}. {q.title}</span>
                  <span className={`badge status-${q.status === 'submitted' ? 'published' : q.status === 'draft' ? 'verified' : 'draft'}`}>
                    {q.status === 'not_started' ? 'new' : q.status}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </aside>

        {activeQuestion && activeDraft && (
          <main className="desk candidate-desk">
            <section className="paper candidate-prompt">
              <h1>{activeQuestion.title}</h1>
              <p className="meta">
                {activeQuestion.difficulty} · weight {activeQuestion.points_weight}
                {isLocked ? ' · Submitted & locked' : ''}
              </p>
              <p className="statement">{activeQuestion.statement}</p>
              {activeQuestion.constraints && (
                <p className="constraints"><strong>Constraints:</strong> <code>{activeQuestion.constraints}</code></p>
              )}
              <pre className="signature">{`Input:\n${activeQuestion.input_format}\nOutput: ${activeQuestion.output_format}`}</pre>

              {activeQuestion.sample_tests.length > 0 && (
                <div className="block">
                  <h3>Sample tests</h3>
                  <ul className="sample-list">
                    {activeQuestion.sample_tests.map((st, idx) => (
                      <li key={idx} className="sample-box">
                        <div>
                          <span className="meta">Input</span>
                          <pre className="code">{st.input_text}</pre>
                        </div>
                        <div>
                          <span className="meta">Expected</span>
                          <pre className="code">{st.expected_output}</pre>
                        </div>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </section>

            <section className="paper candidate-editor-pane">
              <div className="question-bar">
                <label className="lang-picker">
                  Language
                  <select
                    value={activeDraft.language}
                    disabled={isLocked}
                    onChange={(e) => {
                      const nextLang = e.target.value
                      const patch: Partial<{ language: string; code: string }> = { language: nextLang }
                      if (isAnyStarter(activeDraft.code, activeQuestion.starter)) {
                        patch.code = starterForLanguage(nextLang, activeQuestion.starter)
                      }
                      updateDraft(activeQuestion.id, patch)
                    }}
                  >
                    {state.allowed_languages.map((lang) => (
                      <option key={lang} value={lang}>{LANGUAGE_LABELS[lang] ?? lang}</option>
                    ))}
                  </select>
                </label>
                {isLocked && <span className="badge status-published">Locked</span>}
              </div>

              <div className="editor candidate-editor">
                <Editor
                  height="100%"
                  language={activeDraft.language}
                  value={activeDraft.code}
                  onMount={handleEditorMount}
                  onChange={(v) => {
                    if (!isLocked) updateDraft(activeQuestion.id, { code: v ?? '' })
                  }}
                  options={{
                    readOnly: isLocked,
                    fontFamily: "'JetBrains Mono', monospace",
                    fontSize: 14,
                    minimap: { enabled: false },
                    scrollBeyondLastLine: false,
                    tabSize: 4,
                    padding: { top: 12 },
                  }}
                />
              </div>

              <div className="actions">
                <button
                  type="button"
                  className="chip"
                  disabled={isLocked || runningSamples}
                  onClick={handleRunSamples}
                >
                  {runningSamples ? 'Running samples…' : 'Run samples'}
                </button>
                <button
                  type="button"
                  className="grade"
                  disabled={isLocked || submittingQ}
                  onClick={handleSubmitQuestion}
                >
                  {isLocked ? 'Submitted' : submittingQ ? 'Submitting…' : 'Submit question'}
                </button>
              </div>

              {activeSampleRun && (
                <div className="sample-results">
                  <p className="meta">
                    Sample results ({activeSampleRun.remaining_runs_in_window} runs left this minute)
                  </p>
                  {activeSampleRun.fatal && <pre className="err">{activeSampleRun.fatal.error}</pre>}
                  {activeSampleRun.tests.length > 0 && (
                    <ol className="tests">
                      {activeSampleRun.tests.map((t) => (
                        <li key={t.name} className={t.passed ? 'pass' : 'fail'}>
                          <span className="hand tick">{t.passed ? '✓' : '✗'}</span>
                          <div className="io">
                            <div><span className="io-label">input</span> <code>{t.input || '(empty)'}</code></div>
                            <div><span className="io-label">expected</span> <code>{t.expected || '(empty)'}</code></div>
                          </div>
                          {!t.passed && (
                            <span className="miss">
                              {t.error ? t.error : <>got <code>{t.got || '(empty)'}</code></>}
                            </span>
                          )}
                        </li>
                      ))}
                    </ol>
                  )}
                </div>
              )}
            </section>
          </main>
        )}
      </div>
    </div>
  )
}
