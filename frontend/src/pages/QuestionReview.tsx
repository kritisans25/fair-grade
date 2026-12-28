import { useCallback, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import * as api from '../api'
import type { GateResult, QuestionDetail, QuestionJob, RubricCriterion, TestCase } from '../types'

const GATE_ORDER = ['G1', 'G2', 'G3', 'G4', 'G5', 'G6', 'G7', 'G8'] as const
const TIER_LABELS = ['O(1) / O(log n)', 'O(n)', 'O(n log n)', 'O(n²)', 'O(n³) or worse']

interface FormState {
  title: string
  difficulty: string
  statement: string
  input_format: string
  output_format: string
  constraints: string
  starter: string
  checker_kind: 'tokens' | 'float' | 'custom'
  custom_checker: string
  reference_solution: string
  brute_force_solution: string
  gen_small_source: string
  generator_source: string
  validate_source: string
  start_n: number
  max_n: number
  target_tier: number
  rubric: RubricCriterion[]
}

function toForm(q: QuestionDetail): FormState {
  return {
    title: q.title,
    difficulty: q.difficulty,
    statement: q.statement,
    input_format: q.input_format,
    output_format: q.output_format,
    constraints: q.constraints,
    starter: q.starter,
    checker_kind: q.checker_kind,
    custom_checker: q.custom_checker ?? '',
    reference_solution: q.reference_solution,
    brute_force_solution: q.brute_force_solution,
    gen_small_source: q.gen_small_source,
    generator_source: q.generator_source,
    validate_source: q.validate_source,
    start_n: q.start_n,
    max_n: q.max_n,
    target_tier: q.target_tier,
    rubric: q.rubric.map((r) => ({ ...r })),
  }
}

export default function QuestionReview({ onUnauthorized }: { onUnauthorized: () => void }) {
  const { id } = useParams<{ id: string }>()
  return <QuestionReviewInner key={id ?? ''} id={id ?? ''} onUnauthorized={onUnauthorized} />
}

function QuestionReviewInner({ id, onUnauthorized }: { id: string; onUnauthorized: () => void }) {
  const [question, setQuestion] = useState<QuestionDetail | null>(null)
  const [form, setForm] = useState<FormState | null>(null)
  const [loading, setLoading] = useState(Boolean(id))
  const [notFound, setNotFound] = useState(false)
  const [saving, setSaving] = useState(false)
  const [publishing, setPublishing] = useState(false)
  const [job, setJob] = useState<QuestionJob | null>(null)
  const [message, setMessage] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [newTestInput, setNewTestInput] = useState('')
  const [newTestExpected, setNewTestExpected] = useState('')
  const [newTestSample, setNewTestSample] = useState(false)

  const loadQuestion = useCallback(async () => {
    if (!id) return
    try {
      const q = await api.getQuestion(id)
      setQuestion(q)
      setForm(toForm(q))
    } catch (err: unknown) {
      if (err instanceof api.ApiError && err.status === 401) {
        onUnauthorized()
        return
      }
      if (err instanceof api.ApiError && err.status === 404) {
        setNotFound(true)
        return
      }
      setError((err as Error).message)
    } finally {
      setLoading(false)
    }
  }, [id, onUnauthorized])

  useEffect(() => {
    if (!id) return
    let active = true
    api.getQuestion(id)
      .then((q) => {
        if (!active) return
        setQuestion(q)
        setForm(toForm(q))
      })
      .catch((err: unknown) => {
        if (!active) return
        if (err instanceof api.ApiError && err.status === 401) {
          onUnauthorized()
          return
        }
        if (err instanceof api.ApiError && err.status === 404) {
          setNotFound(true)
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
  }, [id, onUnauthorized])

  useEffect(() => {
    if (!job || job.status === 'done' || job.status === 'failed') return
    let active = true
    const timer = setInterval(() => {
      api.getJob(job.id)
        .then((next) => {
          if (!active) return
          setJob(next)
          if (next.status === 'done') {
            setMessage(next.step)
            void loadQuestion()
          } else if (next.status === 'failed') {
            setError(next.error ?? 'Verification failed.')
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
    }, 1000)
    return () => {
      active = false
      clearInterval(timer)
    }
  }, [job, loadQuestion, onUnauthorized])

  const saveChanges = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!question || !form || saving) return
    setSaving(true)
    setError(null)
    setMessage(null)
    try {
      const updated = await api.updateQuestion(question.id, {
        ...form,
        custom_checker: form.checker_kind === 'custom' ? form.custom_checker : null,
      })
      setQuestion(updated)
      setForm(toForm(updated))
      setMessage(
        updated.verification_results.stale
          ? 'Saved. Because a solution, generator, checker, sizing, or rubric changed, status reset to draft — re-run checks before publishing.'
          : 'Saved changes.',
      )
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

  const rerunChecks = async () => {
    if (!question || (job && (job.status === 'queued' || job.status === 'running'))) return
    setError(null)
    setMessage(null)
    try {
      const started = await api.verifyQuestion(question.id)
      setJob(started)
    } catch (err: unknown) {
      if (err instanceof api.ApiError && err.status === 401) {
        onUnauthorized()
        return
      }
      setError((err as Error).message)
    }
  }

  const handlePublish = async () => {
    if (!question || question.status !== 'verified' || publishing) return
    setPublishing(true)
    setError(null)
    setMessage(null)
    try {
      const pub = await api.publishQuestion(question.id)
      setQuestion(pub)
      setForm(toForm(pub))
      setMessage('Question published.')
    } catch (err: unknown) {
      if (err instanceof api.ApiError && err.status === 401) {
        onUnauthorized()
        return
      }
      setError((err as Error).message)
    } finally {
      setPublishing(false)
    }
  }

  const updateRubric = (idx: number, patch: Partial<RubricCriterion>) => {
    setForm((prev) =>
      prev ? { ...prev, rubric: prev.rubric.map((r, i) => (i === idx ? { ...r, ...patch } : r)) } : prev,
    )
  }

  const addRubricRow = () => {
    setForm((prev) =>
      prev
        ? {
            ...prev,
            rubric: [
              ...prev.rubric,
              { id: `criterion_${prev.rubric.length + 1}`, description: '', points: 2 },
            ],
          }
        : prev,
    )
  }

  const removeRubricRow = (idx: number) => {
    setForm((prev) => (prev ? { ...prev, rubric: prev.rubric.filter((_, i) => i !== idx) } : prev))
  }

  const handleAddTest = async () => {
    if (!question || !newTestInput.trim()) return
    setError(null)
    try {
      await api.createTestCase(question.id, {
        input_text: newTestInput,
        expected_output: newTestExpected,
        is_sample: newTestSample,
        origin: 'author',
        order: question.test_cases.length,
      })
      setNewTestInput('')
      setNewTestExpected('')
      setNewTestSample(false)
      setMessage('Test case added. Status reset to draft — re-run checks to verify.')
      await loadQuestion()
    } catch (err: unknown) {
      setError((err as Error).message)
    }
  }

  const handleUpdateTest = async (tc: TestCase, patch: { input_text?: string; expected_output?: string; is_sample?: boolean }) => {
    if (!question) return
    setError(null)
    try {
      await api.updateTestCase(question.id, tc.id, patch)
      setMessage('Test case updated. Status reset to draft — re-run checks to verify.')
      await loadQuestion()
    } catch (err: unknown) {
      setError((err as Error).message)
    }
  }

  const handleDeleteTest = async (tc: TestCase) => {
    if (!question) return
    setError(null)
    try {
      await api.deleteTestCase(question.id, tc.id)
      setMessage('Test case deleted. Status reset to draft — re-run checks to verify.')
      await loadQuestion()
    } catch (err: unknown) {
      setError((err as Error).message)
    }
  }

  if (loading) {
    return (
      <main className="review-wrap">
        <section className="paper questions-sheet">
          <p className="lede">Loading question review…</p>
        </section>
      </main>
    )
  }

  if (notFound || !question || !form) {
    return (
      <main className="review-wrap">
        <section className="paper questions-sheet">
          <h1>Question not found</h1>
          <p className="lede">{error ?? 'This question does not exist or belongs to another recruiter.'}</p>
          <Link to="/questions" className="q-open">← Back to My questions</Link>
        </section>
      </main>
    )
  }

  const gates = question.verification_results.gates ?? {}
  const checking = Boolean(job && (job.status === 'queued' || job.status === 'running'))
  const vr = question.verification_results

  return (
    <main className="review-wrap">
      <section className="paper review-sheet" aria-label="Question review">
        <div className="review-top">
          <div>
            <Link to="/questions" className="back-link">← My questions</Link>
            <div className="q-title-row">
              <h1>{question.title}</h1>
              <span className={`badge status-${question.status}`}>{question.status}</span>
            </div>
            <p className="meta">
              {question.difficulty} · {question.test_count} tests · target {question.target} or better
              {vr.sandbox ? ` · verified in ${vr.sandbox}` : ''}
            </p>
          </div>
          <div className="review-actions">
            <Link to={`/questions/${question.id}`} className="chip">Try this question →</Link>
            <button type="button" className="chip" onClick={rerunChecks} disabled={checking}>
              {checking ? 'Checking…' : 'Re-run checks'}
            </button>
            <button
              type="button"
              className="grade publish-btn"
              onClick={handlePublish}
              disabled={question.status !== 'verified' || publishing || checking}
              title={question.status === 'verified' ? 'Publish this verified question' : 'Pass gates G1–G5 and G7 first'}
            >
              {question.status === 'published' ? 'Published' : publishing ? 'Publishing…' : 'Publish'}
            </button>
          </div>
        </div>

        {error && <div className="error" role="alert">{error}</div>}
        {message && <div className="note">{message}</div>}
        {vr.stale && (
          <div className="stale-banner">
            <strong>Checks are out of date:</strong> {vr.stale_reason ?? 'Question was edited.'} Re-run checks to verify again.
          </div>
        )}
        {vr.repair_attempted && (
          <div className="note">
            Automatic repair loop ran once after gate(s) {(vr.repaired_from_gates ?? []).join(', ')} failed.
            {vr.repair_error ? ` Repair error: ${vr.repair_error}` : ''}
          </div>
        )}

        {checking && job && (
          <div className="job-banner" aria-live="polite">
            <div className="job-head">
              <strong>{job.step}</strong>
              <span>{job.progress}%</span>
            </div>
            <div className="progress-track">
              <div className="progress-fill" style={{ width: `${Math.max(4, job.progress)}%` }} />
            </div>
          </div>
        )}

        <section className="review-section">
          <h2>Verification gates (G1–G8)</h2>
          <p className="hint">
            Status becomes <strong>verified</strong> when G1–G5, G7, and G8 pass. G6 warns when brute force is not
            separated from the reference solution.
          </p>
          <div className="gates-grid">
            {GATE_ORDER.map((gid) => (
              <GateCard key={gid} id={gid} gate={gates[gid]} />
            ))}
          </div>
        </section>

        {question.llm_usage.length > 0 && (
          <section className="review-section">
            <h2>LLM cost & timing</h2>
            <p className="meta">
              {question.llm_summary.calls} call(s) · {question.llm_summary.total_tokens.toLocaleString()} tokens
              ({question.llm_summary.prompt_tokens.toLocaleString()} in / {question.llm_summary.completion_tokens.toLocaleString()} out)
              · {question.llm_summary.elapsed_s.toFixed(2)}s total
              {question.llm_summary.models.length > 0 ? ` · ${question.llm_summary.models.join(', ')}` : ''}
            </p>
            <table className="usage-table">
              <thead>
                <tr>
                  <th>Purpose</th>
                  <th>Model</th>
                  <th>In tokens</th>
                  <th>Out tokens</th>
                  <th>Total</th>
                  <th>Time</th>
                  <th>OK</th>
                </tr>
              </thead>
              <tbody>
                {question.llm_usage.map((u, i) => (
                  <tr key={i}>
                    <td><code>{u.purpose}</code></td>
                    <td>{u.model}</td>
                    <td>{u.prompt_tokens.toLocaleString()}</td>
                    <td>{u.completion_tokens.toLocaleString()}</td>
                    <td>{u.total_tokens.toLocaleString()}</td>
                    <td>{u.elapsed_s.toFixed(2)}s</td>
                    <td>{u.ok ? '✓' : '✗'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        )}

        <form className="author-form review-section" onSubmit={saveChanges}>
          <h2>Editable specification</h2>
          <div className="field-row">
            <label>
              <span>Title</span>
              <input value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} required />
            </label>
            <label>
              <span>Difficulty</span>
              <select value={form.difficulty} onChange={(e) => setForm({ ...form, difficulty: e.target.value })}>
                <option value="Easy">Easy</option>
                <option value="Medium">Medium</option>
                <option value="Hard">Hard</option>
              </select>
            </label>
            <label>
              <span>Target growth tier</span>
              <select
                value={form.target_tier}
                onChange={(e) => setForm({ ...form, target_tier: Number(e.target.value) })}
              >
                {TIER_LABELS.map((label, i) => (
                  <option key={label} value={i}>{i}: {label}</option>
                ))}
              </select>
            </label>
          </div>

          <label>
            <span>Statement</span>
            <textarea rows={5} value={form.statement} onChange={(e) => setForm({ ...form, statement: e.target.value })} required />
          </label>
          <div className="field-row two-col">
            <label>
              <span>Input format</span>
              <textarea rows={3} value={form.input_format} onChange={(e) => setForm({ ...form, input_format: e.target.value })} required />
            </label>
            <label>
              <span>Output format</span>
              <textarea rows={3} value={form.output_format} onChange={(e) => setForm({ ...form, output_format: e.target.value })} required />
            </label>
          </div>
          <label>
            <span>Constraints</span>
            <input value={form.constraints} onChange={(e) => setForm({ ...form, constraints: e.target.value })} />
          </label>

          <div className="field-row">
            <label>
              <span>Checker</span>
              <select
                value={form.checker_kind}
                onChange={(e) => setForm({ ...form, checker_kind: e.target.value as 'tokens' | 'float' | 'custom' })}
              >
                <option value="tokens">tokens</option>
                <option value="float">float</option>
                <option value="custom">custom</option>
              </select>
            </label>
            <label>
              <span>start_n</span>
              <input
                type="number"
                min={1}
                value={form.start_n}
                onChange={(e) => setForm({ ...form, start_n: Number(e.target.value) })}
              />
            </label>
            <label>
              <span>max_n</span>
              <input
                type="number"
                min={1}
                value={form.max_n}
                onChange={(e) => setForm({ ...form, max_n: Number(e.target.value) })}
              />
            </label>
          </div>

          {form.checker_kind === 'custom' && (
            <label>
              <span>Custom checker (Python)</span>
              <textarea
                rows={8}
                className="mono"
                value={form.custom_checker}
                onChange={(e) => setForm({ ...form, custom_checker: e.target.value })}
              />
            </label>
          )}

          <label>
            <span>Starter code (Python)</span>
            <textarea
              rows={5}
              className="mono"
              value={form.starter}
              onChange={(e) => setForm({ ...form, starter: e.target.value })}
            />
          </label>

          <div className="field-row two-col">
            <label>
              <span>Reference solution (Python)</span>
              <textarea
                rows={12}
                className="mono"
                value={form.reference_solution}
                onChange={(e) => setForm({ ...form, reference_solution: e.target.value })}
              />
            </label>
            <label>
              <span>Brute-force solution (Python)</span>
              <textarea
                rows={12}
                className="mono"
                value={form.brute_force_solution}
                onChange={(e) => setForm({ ...form, brute_force_solution: e.target.value })}
              />
            </label>
          </div>

          <div className="field-row two-col">
            <label>
              <span>gen_small(rng)</span>
              <textarea
                rows={8}
                className="mono"
                value={form.gen_small_source}
                onChange={(e) => setForm({ ...form, gen_small_source: e.target.value })}
              />
            </label>
            <label>
              <span>gen(n, rng)</span>
              <textarea
                rows={8}
                className="mono"
                value={form.generator_source}
                onChange={(e) => setForm({ ...form, generator_source: e.target.value })}
              />
            </label>
          </div>

          <label>
            <span>validate(input_text)</span>
            <textarea
              rows={8}
              className="mono"
              value={form.validate_source}
              onChange={(e) => setForm({ ...form, validate_source: e.target.value })}
            />
          </label>

          <div className="rubric-editor">
            <div className="section-head">
              <h3>Rubric ({form.rubric.reduce((acc, r) => acc + (Number(r.points) || 0), 0)} pts)</h3>
              <button type="button" className="chip" onClick={addRubricRow}>+ Add criterion</button>
            </div>
            {form.rubric.map((r, idx) => (
              <div key={idx} className="rubric-row">
                <input
                  value={r.id}
                  onChange={(e) => updateRubric(idx, { id: e.target.value })}
                  placeholder="id"
                  aria-label="Criterion ID"
                />
                <input
                  value={r.description}
                  onChange={(e) => updateRubric(idx, { description: e.target.value })}
                  placeholder="Logic criterion (no syntax/style)"
                  aria-label="Criterion description"
                />
                <input
                  type="number"
                  min={1}
                  max={20}
                  value={r.points}
                  onChange={(e) => updateRubric(idx, { points: Number(e.target.value) })}
                  aria-label="Criterion points"
                />
                <button type="button" className="chip quiet" onClick={() => removeRubricRow(idx)}>Remove</button>
              </div>
            ))}
          </div>

          <div className="actions inline-actions">
            <button type="submit" className="grade" disabled={saving}>
              {saving ? 'Saving…' : 'Save changes'}
            </button>
            <span className="hint">Editing code, generators, checker, sizing, or rubric resets status to draft.</span>
          </div>
        </form>

        <section className="review-section">
          <h2>Test cases ({question.test_cases.length})</h2>
          <p className="hint">
            Expected outputs are computed from the reference solution by G4 when checks run.
          </p>
          <div className="test-edit-list">
            {question.test_cases.map((tc) => (
              <EditableTestRow
                key={tc.id}
                tc={tc}
                onSave={(patch) => void handleUpdateTest(tc, patch)}
                onDelete={() => void handleDeleteTest(tc)}
              />
            ))}
          </div>

          <div className="add-test-box">
            <h3>Add test case</h3>
            <div className="field-row two-col">
              <label>
                <span>Input</span>
                <textarea rows={2} className="mono" value={newTestInput} onChange={(e) => setNewTestInput(e.target.value)} />
              </label>
              <label>
                <span>Expected output (optional for non-sample)</span>
                <textarea rows={2} className="mono" value={newTestExpected} onChange={(e) => setNewTestExpected(e.target.value)} />
              </label>
            </div>
            <div className="actions inline-actions">
              <label className="checkbox-inline">
                <input type="checkbox" checked={newTestSample} onChange={(e) => setNewTestSample(e.target.checked)} />
                Sample test (checked by G1)
              </label>
              <button type="button" className="chip" onClick={() => void handleAddTest()}>Add test</button>
            </div>
          </div>
        </section>
      </section>
    </main>
  )
}

function GateCard({ id, gate }: { id: string; gate?: GateResult }) {
  if (!gate) {
    return (
      <div className="gate-card gate-pending">
        <div className="gate-head">
          <strong>{id}</strong>
          <span className="badge status-draft">Not run</span>
        </div>
        <p className="gate-detail">Click “Re-run checks” to evaluate this gate.</p>
      </div>
    )
  }
  const cls = gate.passed ? 'gate-pass' : gate.warning ? 'gate-warn' : 'gate-fail'
  const label = gate.passed ? 'Pass' : gate.warning ? 'Warning' : 'Fail'
  const cx = gate.counterexample
  return (
    <div className={`gate-card ${cls}`}>
      <div className="gate-head">
        <strong>{gate.id}: {gate.name}</strong>
        <span className={`badge ${cls}`}>{label}</span>
      </div>
      <p className="gate-detail">{gate.detail}</p>
      {cx && (
        <details className="gate-cx" open={!gate.passed}>
          <summary>Counterexample / failure details</summary>
          {cx.source && <p className="hint">Source: {cx.source}</p>}
          {cx.error && <pre className="err">{cx.error}</pre>}
          {cx.input && (
            <div>
              <span className="io-label">Input</span>
              <pre className="code">{cx.input}</pre>
            </div>
          )}
          {cx.expected != null && (
            <div>
              <span className="io-label">Expected</span>
              <pre className="code">{cx.expected}</pre>
            </div>
          )}
          {cx.reference_output != null && (
            <div>
              <span className="io-label">Reference output</span>
              <pre className="code">{cx.reference_output}</pre>
            </div>
          )}
          {cx.brute_output != null && (
            <div>
              <span className="io-label">Brute-force output</span>
              <pre className="code">{cx.brute_output}</pre>
            </div>
          )}
        </details>
      )}
    </div>
  )
}

function EditableTestRow({
  tc,
  onSave,
  onDelete,
}: {
  tc: TestCase
  onSave: (patch: { input_text?: string; expected_output?: string; is_sample?: boolean }) => void
  onDelete: () => void
}) {
  const [inp, setInp] = useState(tc.input_text)
  const [exp, setExp] = useState(tc.expected_output)
  const [isSample, setIsSample] = useState(tc.is_sample)
  const dirty = inp !== tc.input_text || exp !== tc.expected_output || isSample !== tc.is_sample

  return (
    <div className="test-edit-row">
      <div className="test-edit-meta">
        <span className="badge status-draft">{isSample ? 'sample' : tc.origin}</span>
        <label className="checkbox-inline">
          <input type="checkbox" checked={isSample} onChange={(e) => setIsSample(e.target.checked)} />
          Sample
        </label>
        <div className="test-edit-btns">
          <button
            type="button"
            className="chip"
            disabled={!dirty}
            onClick={() => onSave({ input_text: inp, expected_output: exp, is_sample: isSample })}
          >
            Save
          </button>
          <button type="button" className="chip quiet" onClick={onDelete}>Delete</button>
        </div>
      </div>
      <div className="field-row two-col">
        <textarea rows={2} className="mono" value={inp} onChange={(e) => setInp(e.target.value)} aria-label="Test input" />
        <textarea rows={2} className="mono" value={exp} onChange={(e) => setExp(e.target.value)} aria-label="Expected output" />
      </div>
    </div>
  )
}
