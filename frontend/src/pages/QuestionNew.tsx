import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import * as api from '../api'
import type { QuestionJob, SampleTestInput } from '../types'

export default function QuestionNew({ onUnauthorized }: { onUnauthorized: () => void }) {
  const navigate = useNavigate()
  const [rawText, setRawText] = useState('')
  const [samples, setSamples] = useState<SampleTestInput[]>([])
  const [job, setJob] = useState<QuestionJob | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (!job || job.status === 'done' || job.status === 'failed') return
    let active = true
    const timer = setInterval(() => {
      api.getJob(job.id)
        .then((next) => {
          if (!active) return
          setJob(next)
          if (next.status === 'done' && next.question_id != null) {
            navigate(`/questions/${next.question_id}/review`)
          } else if (next.status === 'failed') {
            setError(next.error ?? 'Draft generation failed.')
            setSubmitting(false)
          }
        })
        .catch((err: unknown) => {
          if (!active) return
          if (err instanceof api.ApiError && err.status === 401) {
            onUnauthorized()
            return
          }
          setError((err as Error).message)
          setSubmitting(false)
        })
    }, 1000)
    return () => {
      active = false
      clearInterval(timer)
    }
  }, [job, navigate, onUnauthorized])

  const addSample = () => setSamples((prev) => [...prev, { input_text: '', expected_output: '' }])

  const updateSample = (idx: number, field: keyof SampleTestInput, value: string) => {
    setSamples((prev) => prev.map((s, i) => (i === idx ? { ...s, [field]: value } : s)))
  }

  const removeSample = (idx: number) => {
    setSamples((prev) => prev.filter((_, i) => i !== idx))
  }

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (submitting || rawText.trim().length < 10) return
    setSubmitting(true)
    setError(null)
    try {
      const cleanSamples = samples.filter((s) => s.input_text.trim() !== '' || s.expected_output.trim() !== '')
      const started = await api.generateQuestion(rawText.trim(), cleanSamples)
      setJob(started)
    } catch (err: unknown) {
      if (err instanceof api.ApiError && err.status === 401) {
        onUnauthorized()
        return
      }
      setError((err as Error).message)
      setSubmitting(false)
    }
  }

  return (
    <main className="questions-wrap">
      <section className="paper questions-sheet" aria-label="New question from text">
        <div className="question-bar bare-bar">
          <Link to="/questions" className="back-link">← My questions</Link>
        </div>
        <h1>Draft a question</h1>
        <p className="lede">
          Paste any coding problem in plain text. FairGrade drafts the solutions, generators, validator,
          tests, and rubric, checks everything in the sandbox (gates G1–G7), and holds the draft for
          your review. Nothing is published automatically.
        </p>

        {error && <div className="error" role="alert">{error}</div>}

        {job && (job.status === 'queued' || job.status === 'running') && (
          <div className="job-banner" aria-live="polite">
            <div className="job-head">
              <strong>{job.step}</strong>
              <span>{job.progress}%</span>
            </div>
            <div className="progress-track">
              <div className="progress-fill" style={{ width: `${Math.max(4, job.progress)}%` }} />
            </div>
            <p className="hint">Running in the background — you can stay on this page while gates execute.</p>
          </div>
        )}

        <form className="author-form" onSubmit={submit}>
          <label>
            <span>Question text</span>
            <textarea
              rows={10}
              required
              minLength={10}
              value={rawText}
              onChange={(e) => setRawText(e.target.value)}
              disabled={submitting}
              placeholder="Paste the problem statement, input/output format, constraints, and sample examples…"
            />
          </label>

          <div className="samples-editor">
            <div className="section-head">
              <h2>Optional explicit sample tests (checked verbatim by G1)</h2>
              <button type="button" className="chip" onClick={addSample} disabled={submitting}>
                + Add sample
              </button>
            </div>
            {samples.length === 0 && (
              <p className="hint">
                If left empty, FairGrade extracts samples from the pasted text above. Add rows here to
                pin exact expected outputs.
              </p>
            )}
            {samples.map((s, idx) => (
              <div key={idx} className="sample-pair">
                <label>
                  <span>Sample {idx + 1} input</span>
                  <textarea
                    rows={3}
                    value={s.input_text}
                    onChange={(e) => updateSample(idx, 'input_text', e.target.value)}
                    disabled={submitting}
                    className="mono"
                  />
                </label>
                <label>
                  <span>Sample {idx + 1} expected</span>
                  <textarea
                    rows={3}
                    value={s.expected_output}
                    onChange={(e) => updateSample(idx, 'expected_output', e.target.value)}
                    disabled={submitting}
                    className="mono"
                  />
                </label>
                <button type="button" className="chip quiet remove-btn" onClick={() => removeSample(idx)} disabled={submitting}>
                  Remove
                </button>
              </div>
            ))}
          </div>

          <div className="actions inline-actions">
            <button type="submit" className="grade" disabled={submitting || rawText.trim().length < 10}>
              {submitting ? 'Generating & verifying…' : 'Generate & verify'}
            </button>
            <Link to="/questions" className="hint">Cancel</Link>
          </div>
        </form>
      </section>
    </main>
  )
}
